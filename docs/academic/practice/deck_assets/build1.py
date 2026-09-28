# -*- coding: utf-8 -*-
import sys, shutil
sys.path.insert(0, '/tmp/claude-1000/-home-plat-fedora-Projects-diploma-docs/10d05db5-32e6-45ac-a7d5-28be3d506578/scratchpad')
from pptx import Presentation
from pptx.util import Pt, Inches
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from design import *

DST = 'docs/academic/practice/03_презентація_demo3.pptx'
FIG = '/tmp/claude-1000/-home-plat-fedora-Projects-diploma-docs/10d05db5-32e6-45ac-a7d5-28be3d506578/scratchpad/fig'

prs = Presentation()
prs.slide_width, prs.slide_height = W, H
BLANK = prs.slide_layouts[6]
new = lambda: prs.slides.add_slide(BLANK)

# ─── 1 · титул ────────────────────────────────────────────────────────────
s = new()
bg = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, W, H)
bg.fill.solid(); bg.fill.fore_color.rgb = INK
bg.line.fill.background(); bg.shadow.inherit = False
text(s, Inches(1.6), Inches(3.2), Inches(14.5), Inches(3.0), [
    'Візуально керована навігація', 'автономного агента', 'в динамічному середовищі з перешкодами',
], size=48, font=SERIF, color=WHITE, bold=True, spacing=6, line=1.12)
text(s, Inches(1.6), Inches(6.9), Inches(12), Inches(0.5),
     ['Магістерська кваліфікаційна робота · звіт за результатами практики'],
     size=17, color=RGBColor(0x8F, 0x9B, 0xB0), spacing=0)
text(s, Inches(1.6), Inches(7.9), Inches(12), Inches(1.6), [
    'Студент:  Жарківський Віктор Сергійович, гр. КНСШ-21',
    'Керівник:  доцент кафедри, к.т.н. Гентош Леся Ігорівна',
    'Період практики:  10.08.2026 — 26.09.2026',
], size=17, color=RGBColor(0xD8, 0xDE, 0xE6), spacing=7)

# ─── 2 · мета, об'єкт, предмет, завдання, новизна ─────────────────────────
s = new()
heading(s, 'Мета, об’єкт, предмет, завдання, новизна')
LW, RW = Inches(8.4), Inches(9.0)
LX, RX = M, M + LW + Inches(0.7)
y = Inches(2.1)
for ttl, body_t, h in [
    ('МЕТА', 'Зменшення похибки прогнозування керувальних дій автономного агента '
             'за умов тимчасової втрати видимості контрольних точок маршруту — '
             'шляхом удосконалення методу візуально керованої навігації на основі '
             'поєднання візуальних ознак і телеметрії з урахуванням видимості.', Inches(2.5)),
    ('ОБ’ЄКТ', 'Процес візуально керованої навігації автономного агента в динамічному '
               'середовищі з перешкодами за умов неповної видимості контрольних точок.', Inches(1.8)),
    ('ПРЕДМЕТ', 'Методи формування послідовності керувальних дій на основі поєднання '
                'візуальних ознак і телеметрії з урахуванням видимості контрольних точок.', Inches(1.8)),
]:
    card(s, LX, y, LW, h)
    label(s, LX + Inches(0.4), y + Inches(0.3), Inches(4), ttl)
    text(s, LX + Inches(0.4), y + Inches(0.85), LW - Inches(0.8), h - Inches(1.0),
         [body_t], size=15, line=1.2)
    y += h + Inches(0.35)

card(s, RX, Inches(2.1), RW, Inches(4.05))
label(s, RX + Inches(0.4), Inches(2.4), Inches(4), 'ЗАВДАННЯ')
TASKS = [
    'Проаналізувати сучасні методи візуально керованої навігації',
    'Сформувати набір даних: зображення, телеметрія, дії оператора',
    'Удосконалити метод поєднання ознак з урахуванням видимості',
    'Розробити програмну систему та навчити моделі',
    'Дослідити вплив ознак і частки даних виправлень оператора',
    'Обґрунтувати показники оцінювання результатів навігації',
    'Провести експериментальне дослідження та визначити обмеження',
]
ty = Inches(2.95)
for i, t in enumerate(TASKS, 1):
    dot = s.shapes.add_shape(MSO_SHAPE.OVAL, RX + Inches(0.4), ty + Inches(0.02),
                             Inches(0.34), Inches(0.34))
    dot.fill.solid(); dot.fill.fore_color.rgb = CARD_GR
    dot.line.fill.background(); dot.shadow.inherit = False
    tfp = dot.text_frame.paragraphs[0]; r = tfp.add_run(); r.text = str(i)
    r.font.size = Pt(11); r.font.bold = True; r.font.color.rgb = GREEN; r.font.name = SANS
    tfp.alignment = PP_ALIGN.CENTER
    text(s, RX + Inches(0.95), ty, RW - Inches(1.4), Inches(0.4), [t], size=14, spacing=0)
    ty += Inches(0.44)

card(s, RX, Inches(6.4), RW, Inches(2.15), fill=CARD_AM, edge=EDGE_AM, width=Pt(1.4))
label(s, RX + Inches(0.4), Inches(6.7), Inches(6), 'НАУКОВА НОВИЗНА')
text(s, RX + Inches(0.4), Inches(7.2), RW - Inches(0.8), Inches(1.2),
     ['Удосконалено метод візуально керованої навігації шляхом узгодженого поєднання '
      'візуальних ознак і телеметрії зі зміною їхнього внеску залежно від видимості '
      'контрольних точок маршруту.'], size=15, line=1.2)

card(s, RX, Inches(8.85), RW, Inches(1.75), fill=CARD_GR, edge=RGBColor(0xA7, 0xD3, 0xC2))
label(s, RX + Inches(0.4), Inches(9.1), Inches(6), 'ПРАКТИЧНА ЦІННІСТЬ', color=GREEN)
text(s, RX + Inches(0.4), Inches(9.55), RW - Inches(0.8), Inches(1.0),
     ['Програмний комплекс автономної візуальної навігації. Свідоцтво про реєстрацію '
      'авторського права на комп’ютерну програму № 150811 від 10.09.2026.'],
     size=15, line=1.2)

prs.save(DST)
print('part 1 ok, slides:', len(prs.slides._sldIdLst))
