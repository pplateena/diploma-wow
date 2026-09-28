# -*- coding: utf-8 -*-
import os, sys
sys.path.insert(0, '/tmp/claude-1000/-home-plat-fedora-Projects-diploma-docs/10d05db5-32e6-45ac-a7d5-28be3d506578/scratchpad')
from pptx import Presentation
from pptx.util import Pt, Inches
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from design import *

DST = 'docs/academic/practice/03_презентація_demo3.pptx'
FIG = os.path.join(os.path.dirname(os.path.abspath(__file__)))
prs = Presentation(DST)
BLANK = prs.slide_layouts[6]
new = lambda: prs.slides.add_slide(BLANK)

# ─── 7 · результат 2 ──────────────────────────────────────────────────────
s = new()
heading(s, 'Результат 2 · Виправлення оператора: похибка вгору, втручання вниз',
        'Однофакторний експеримент: ті самі чисті дані, та сама архітектура, змінюється лише кратність повторення даних виправлення')
s.shapes.add_picture(f'{FIG}/dagger.png', M, Inches(2.6), width=Inches(10.8))

RX4 = M + Inches(11.4)
RW4 = W - RX4 - M
card(s, RX4, Inches(2.6), RW4, Inches(3.1), fill=CARD_AM, edge=EDGE_AM, width=Pt(1.4))
label(s, RX4 + Inches(0.4), Inches(2.9), Inches(7), 'ЩО ВИМІРЯНО')
text(s, RX4 + Inches(0.4), Inches(3.4), RW4 - Inches(0.8), Inches(2.1), [
    'Похибка на відкладеному наборі зростає монотонно з часткою даних виправлень: '
    '0,7258 → 0,8161.',
    'Кількість подій втручання на трасі водночас спадає: 24 → 17, а проміжок між '
     'ними подовжується з 4,6 до 9,2 с.',
], size=15, spacing=8, line=1.2)

card(s, RX4, Inches(6.0), RW4, Inches(2.0), fill=CARD_PK, edge=RGBColor(0xE0, 0xB4, 0xB4))
label(s, RX4 + Inches(0.4), Inches(6.3), Inches(7), 'ПЛАТА', color=RGBColor(0xA8, 0x3A, 0x3A))
text(s, RX4 + Inches(0.4), Inches(6.8), RW4 - Inches(0.8), Inches(1.1),
     ['Утримані ділянки виконуються за 1,13 → 1,98 часу еталона, а відхилення від '
      'траєкторії людини зростає з 3,3 до 6,0 ярда.'], size=15, line=1.2)

card(s, RX4, Inches(8.3), RW4, Inches(2.1), fill=CARD_GR, edge=RGBColor(0xA7, 0xD3, 0xC2), width=Pt(1.4))
label(s, RX4 + Inches(0.4), Inches(8.6), Inches(7), 'ВИСНОВОК', color=GREEN)
text(s, RX4 + Inches(0.4), Inches(9.1), RW4 - Inches(0.8), Inches(1.2),
     ['Моделі не можна оцінювати лише за похибкою прогнозування — потрібні '
      'характеристики керування в середовищі.'], size=15, line=1.2)

# ─── 8 · результат 3 ──────────────────────────────────────────────────────
s = new()
heading(s, 'Результат 3 · Відмови належать трасі, а не моделі',
        'Відкладена траса wild_preserve_stalom: 25 контрольних точок, кластеризація методом зсуву середнього (ширина ядра 55 ярдів). '
        'Підпис кластера — кількість подій · кількість моделей; насиченість кольору зростає з кількістю моделей')
s.shapes.add_picture(f'{FIG}/stalom_map_slide.png', M, Inches(2.55), width=Inches(10.2))

RX5 = Inches(11.4)
RW5 = W - RX5 - M
for i, (v, c) in enumerate([('263', 'події втручання'), ('10', 'моделей'),
                            ('22', 'заїзди'), ('8', 'кластерів')]):
    stat(s, RX5 + i * (RW5 / 4), Inches(2.6), RW5 / 4, v, c, vsize=46)

card(s, RX5, Inches(4.3), RW5, Inches(2.5), fill=CARD_AM, edge=EDGE_AM, width=Pt(1.4))
label(s, RX5 + Inches(0.4), Inches(4.6), Inches(7), 'ГОЛОВНЕ')
text(s, RX5 + Inches(0.4), Inches(5.1), RW5 - Inches(0.8), Inches(1.6),
     ['Жоден кластер не належить одній моделі: щонайменше 6 моделей із 10. '
      'Чотири кластери, які охоплюють 198 із 263 подій — 75 %, — спільні для '
      'всіх десяти моделей.'], size=16, line=1.2)

card(s, RX5, Inches(7.1), RW5, Inches(3.3))
label(s, RX5 + Inches(0.4), Inches(7.4), Inches(7), 'ЩО З ЦЬОГО ВИПЛИВАЄ', color=BODY)
text(s, RX5 + Inches(0.4), Inches(7.9), RW5 - Inches(0.8), Inches(2.3), [
    'Складність зумовлена трасою, а не конкретною моделлю.',
    ('Наслідок для збору даних: не «більше даних», а дані саме у виміряних '
     'місцях відмов.', {'bold': True, 'color': INK}),
    'З 150 подій, для яких це визначено, ціль не спостерігалася у 55,3 % випадків — '
    'решта є обмеженням керування, а не сприйняття.',
], size=15, spacing=8, line=1.2)

prs.save(DST)
print('part 4 ok, slides:', len(prs.slides._sldIdLst))
