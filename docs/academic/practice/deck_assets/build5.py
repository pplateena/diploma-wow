# -*- coding: utf-8 -*-
import os, sys
sys.path.insert(0, '/tmp/claude-1000/-home-plat-fedora-Projects-diploma-docs/10d05db5-32e6-45ac-a7d5-28be3d506578/scratchpad')
from pptx import Presentation
from pptx.util import Pt, Inches
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from design import *

DST = 'docs/academic/practice/03_презентація_demo3.pptx'
prs = Presentation(DST)
BLANK = prs.slide_layouts[6]
new = lambda: prs.slides.add_slide(BLANK)

# ─── 9 · готовність розділів ──────────────────────────────────────────────
s = new()
heading(s, 'Готовність розділів МКР')
CH = [
    ('РОЗДІЛ 1', 'Аналіз предметної області', 85, [
        'Сформульовано постановку задачі візуально керованої навігації',
        'Порівняльний аналіз наявних методів, переваги й обмеження',
        'Проаналізовано дев’ять наукових праць, обґрунтовано вибір методів',
        'Визначено вимоги до системи та її функціональних компонентів',
    ], ['Оформлення за вимогами нормоконтролю',
        'Перевірка бібліографічних описів']),
    ('РОЗДІЛ 2', 'Проєктування та реалізація', 95, [
        'Наскрізний конвеєр: захоплення → виявлення → керування, 43,7 Гц',
        'Телеметрія з растру кадру: 11 полів, 176 бітів, 33 блоки',
        'Модель прогнозування послідовності дій, горизонт 8',
        'Ковзний гейт за видимістю; 14 навчених моделей',
    ], ['Оформлення розділу та ілюстрацій архітектури']),
    ('РОЗДІЛ 3', 'Експериментальні дослідження', 85, [
        'Вплив візуальних ознак і телеметрії на похибку прогнозування',
        'Залежність похибки від частки даних виправлень оператора',
        'Просторовий розподіл відмов; ділянки для збору даних',
        'Сукупність показників оцінювання результатів навігації',
    ], ['Додаткова серія контрольних заїздів за однакових умов',
        'Оформлення результатів дослідження']),
]
CW = (W - 2 * M - Inches(1.0)) / 3
for i, (tag, ttl, pct, done, todo) in enumerate(CH):
    x = M + i * (CW + Inches(0.5))
    card(s, x, Inches(2.2), CW, Inches(8.0))
    label(s, x + Inches(0.4), Inches(2.45), CW - Inches(0.8), tag)
    text(s, x + Inches(0.4), Inches(2.85), CW - Inches(0.8), Inches(0.45), [ttl],
         size=19, font=SERIF, color=INK, bold=True, spacing=0)
    # progress bar
    by, bh = Inches(3.55), Inches(0.34)
    bar = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + Inches(0.4), by,
                             CW - Inches(2.0), bh)
    bar.adjustments[0] = 0.5
    bar.fill.solid(); bar.fill.fore_color.rgb = RGBColor(0xE4, 0xE9, 0xEE)
    bar.line.fill.background(); bar.shadow.inherit = False; bar.text_frame.text = ''
    fillw = int((CW - Inches(2.0)) * pct / 100)
    fg = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + Inches(0.4), by, fillw, bh)
    fg.adjustments[0] = 0.5
    fg.fill.solid(); fg.fill.fore_color.rgb = GREEN
    fg.line.fill.background(); fg.shadow.inherit = False; fg.text_frame.text = ''
    text(s, x + CW - Inches(1.5), by - Inches(0.14), Inches(1.2), Inches(0.6),
         [f'{pct} %'], size=24, font=SERIF, color=INK, bold=True,
         align=PP_ALIGN.RIGHT, spacing=0)
    text(s, x + Inches(0.4), Inches(4.3), CW - Inches(0.8), Inches(0.35),
         ['ОТРИМАНО'], size=12, color=GREEN, bold=True, spacing=0)
    bullets(s, x + Inches(0.4), Inches(4.75), CW - Inches(0.8), Inches(3.0), done,
            size=14, gap=7)
    text(s, x + Inches(0.4), Inches(7.9), CW - Inches(0.8), Inches(0.35),
         ['ПОТРЕБУЄ ЗАВЕРШЕННЯ'], size=12, color=AMBER, bold=True, spacing=0)
    bullets(s, x + Inches(0.4), Inches(8.35), CW - Inches(0.8), Inches(1.5), todo,
            size=14, gap=7, color=MUTED)

# ─── 10 · висновки ────────────────────────────────────────────────────────
s = new()
heading(s, 'Висновки за результатами практики')
CONCL = [
    ('Удосконалено метод', 'візуально керованої навігації шляхом узгодженого поєднання '
     'візуальних ознак і телеметрії зі зміною їхнього внеску залежно від видимості '
     'контрольних точок маршруту.', CARD_AM, EDGE_AM, AMBER),
    ('Встановлено експериментально', 'що невибіркове поєднання візуальних ознак із '
     'телеметрією погіршує дотримання цілі: частка керування у бік точки падає з '
     '92,6 % до 75,5 %, за 86,9 % у людини-пілота.', CARD, EDGE, BODY),
    ('Досліджено вплив частки даних виправлень', 'оператора на похибку прогнозування '
     'та встановлено необхідність оцінювання моделей не лише за похибкою, а й за '
     'результатами проходження маршруту.', CARD, EDGE, BODY),
    ('Встановлено просторове зосередження відмов', 'на окремих ділянках маршруту: '
     '263 події втручання на 22 заїздах, 8 кластерів. Жоден не належить одній '
     'моделі — щонайменше 6 із 10, а чотири спільні для всіх десяти. Це визначає '
     'ділянки для цільового збору даних.', CARD, EDGE, BODY),
    ('Розроблено програмний комплекс', 'автономної візуальної навігації. Практичну '
     'реалізацію підтверджено свідоцтвом про реєстрацію авторського права на '
     'комп’ютерну програму № 150811 від 10.09.2026.', CARD_GR,
     RGBColor(0xA7, 0xD3, 0xC2), GREEN),
]
y = Inches(2.2)
for i, (ttl, body_t, fill, edge, col) in enumerate(CONCL, 1):
    h = Inches(1.55)
    card(s, M, y, W - 2 * M, h, fill=fill, edge=edge)
    num = s.shapes.add_shape(MSO_SHAPE.OVAL, M + Inches(0.45), y + Inches(0.42),
                             Inches(0.7), Inches(0.7))
    num.fill.solid(); num.fill.fore_color.rgb = WHITE
    num.line.color.rgb = edge; num.line.width = Pt(1.2); num.shadow.inherit = False
    pn = num.text_frame.paragraphs[0]; rn = pn.add_run(); rn.text = str(i)
    rn.font.size = Pt(18); rn.font.bold = True; rn.font.color.rgb = col
    rn.font.name = SERIF; pn.alignment = PP_ALIGN.CENTER
    text(s, M + Inches(1.45), y + Inches(0.32), W - 2 * M - Inches(2.0), Inches(1.0), [
        (ttl + ' — ', {'bold': True, 'size': 17, 'color': col, 'font': SANS}),
    ], spacing=0)
    text(s, M + Inches(1.45), y + Inches(0.78), W - 2 * M - Inches(2.0), Inches(0.8),
         [body_t], size=15, line=1.15, spacing=0)
    y += h + Inches(0.18)

prs.save(DST)
print('part 5 ok, slides:', len(prs.slides._sldIdLst))
