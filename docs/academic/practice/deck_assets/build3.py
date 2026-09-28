# -*- coding: utf-8 -*-
import sys
sys.path.insert(0, '/tmp/claude-1000/-home-plat-fedora-Projects-diploma-docs/10d05db5-32e6-45ac-a7d5-28be3d506578/scratchpad')
from pptx import Presentation
from pptx.util import Pt, Inches
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from design import *

DST = 'docs/academic/practice/03_презентація_demo3.pptx'
FIG = '/tmp/claude-1000/-home-plat-fedora-Projects-diploma-docs/10d05db5-32e6-45ac-a7d5-28be3d506578/scratchpad/fig'
prs = Presentation(DST)
BLANK = prs.slide_layouts[6]
new = lambda: prs.slides.add_slide(BLANK)

# ─── 5 · набір даних ──────────────────────────────────────────────────────
s = new()
heading(s, 'Власні набори даних',
        'Записано й перевірено скануванням усіх епізодів: телеметрія кодується у самому кадрі, тому не може розсинхронізуватися із зображенням')
STATS = [('103', 'заїзди'), ('198 507', 'кадрів'), ('404 095', 'тактів телеметрії'),
         ('2 год 34 хв', 'польоту'), ('43,7 Гц', 'частота запису'), ('0', 'збоїв декодування')]
SW = (W - 2 * M) / 6
for i, (v, c) in enumerate(STATS):
    x = M + i * SW
    if i:
        ln = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, Inches(2.5), Pt(1), Inches(1.5))
        ln.fill.solid(); ln.fill.fore_color.rgb = EDGE
        ln.line.fill.background(); ln.shadow.inherit = False
    stat(s, x, Inches(2.4), SW, v, c, vsize=30 if len(v) > 9 else (40 if len(v) > 6 else 50))

s.shapes.add_picture(f'{FIG}/data.png', M, Inches(4.7), width=Inches(10.6))

RX3 = M + Inches(11.2)
RW3 = W - RX3 - M
card(s, RX3, Inches(4.7), RW3, Inches(2.9))
label(s, RX3 + Inches(0.4), Inches(5.0), Inches(7), 'ЩО В НАБОРІ', color=BODY)
bullets(s, RX3 + Inches(0.4), Inches(5.5), RW3 - Inches(0.8), Inches(2.1), [
    '19 трас у прямому та зворотному напрямках',
    '26 різних їздових тварин — змінний вигляд апарата',
    '1 241 розмічений кадр, з них 84 без контрольних точок',
    'телеметрія у кадрі: 11 полів, 176 бітів, 33 блоки',
], size=14, gap=5)

card(s, RX3, Inches(7.8), RW3, Inches(2.6), fill=CARD_AM, edge=EDGE_AM, width=Pt(1.4))
label(s, RX3 + Inches(0.4), Inches(8.1), Inches(7), 'ЧАС ПІД КЕРУВАННЯМ')
text(s, RX3 + Inches(0.4), Inches(8.6), RW3 - Inches(0.8), Inches(1.7), [
    'Оператор — 1 год 03 хв, із них 63 % тактів містять фактичний рух маніпулятора.',
    'Політика — 1 год 30 хв.',
    'Середній заїзд — 90 с.',
], size=15, spacing=5)

# ─── 6 · результат 1 ──────────────────────────────────────────────────────
s = new()
heading(s, 'Результат 1 · Покадрової точності виявлення не достатньо',
        'Експериментальне дослідження, розділ 3')
card(s, M, Inches(2.5), Inches(8.6), Inches(3.3))
label(s, M + Inches(0.4), Inches(2.8), Inches(6), 'ПРИПУЩЕННЯ')
text(s, M + Inches(0.4), Inches(3.25), Inches(7.8), Inches(0.9),
     ['Високі значення покадрових показників виявлення контрольних точок є '
      'достатніми для успішного автономного проходження маршруту.'], size=15, line=1.2)
text(s, M + Inches(0.4), Inches(4.4), Inches(7.8), Inches(1.2), [
    ('mAP50 = 0,9612 — і жодного проходження траси без втручань оператора.',
     {'bold': True, 'size': 16, 'color': INK}),
    ('44,7 % подій втручання почалися за умови, що ціль була видна (264 події, 22 заїзди).',
     {'size': 14, 'color': BODY}),
], spacing=6)

card(s, M, Inches(6.1), Inches(8.6), Inches(4.3), fill=CARD_AM, edge=EDGE_AM, width=Pt(1.4))
label(s, M + Inches(0.4), Inches(6.4), Inches(6), 'ГІПОТЕЗА')
text(s, M + Inches(0.4), Inches(6.85), Inches(7.8), Inches(1.0),
     ['Невибіркове поєднання візуальних ознак із телеметрією погіршує дотримання '
      'цілі, тому внесок джерел слід змінювати залежно від видимості.'], size=15, line=1.2)
text(s, M + Inches(0.4), Inches(8.1), Inches(7.8), Inches(2.1), [
    ('Результат — ковзний гейт (α = 0,10; τ = 0,30)', {'bold': True, 'size': 16, 'color': AMBER}),
    'Гілка зображення приглушується вдесятеро, доки ціль видно, і відпускається '
    'повністю, щойно ціль втрачено.',
    ('Гіпотеза підтвердилась.', {'bold': True, 'size': 15, 'color': GREEN}),
], size=14, spacing=6, line=1.15)

s.shapes.add_picture(f'{FIG}/dose.png', M + Inches(9.3), Inches(3.1), width=Inches(9.0))
text(s, M + Inches(9.3), Inches(9.4), Inches(9.0), Inches(0.8),
     ['Зі зростанням впливу гілки зображення частка керування у бік цілі падає '
      'монотонно на чотирьох незалежно навчених моделях.'],
     size=14, color=MUTED, line=1.2)

prs.save(DST)
print('part 3 ok, slides:', len(prs.slides._sldIdLst))
