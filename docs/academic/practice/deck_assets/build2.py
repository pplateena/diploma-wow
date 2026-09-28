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

# ─── 3 · актуальність і аналоги ───────────────────────────────────────────
s = new()
heading(s, 'Актуальність і аналоги',
        'Візуальна навігація за послідовністю воріт — та сама постановка, що в автономних перегонах безпілотників і в робототехніці')

rows = [
    ('Вхід — лише растр кадру',            '–', '+', '+', '–', '+'),
    ('Працює без інтерфейсу середовища',   '+', '+', '+', '–', '+'),
    ('Навчається з демонстрацій людини',   '–', '+', '+', '–', '+'),
    ('Виконання в реальному часі',         '+', '+', '–', '+', '+'),
    ('Урахування видимості цілі',          '–', '–', '–', '–', '+'),
    ('Обсяг даних', 'симулятор', '5,5 млн кадрів', '~70 тис. год', '—', '198 507 кадрів'),
    ('Обчислювальні ресурси', 'симулятор і політ', 'великомасштабне навчання',
     'промислові обчислення', 'мінімальні', 'один споживчий ГП'),
]
head = ['', 'Swift\n2023', 'CS:GO BC\n2022', 'VPT\n2022', 'Боти з API', 'MountNav']
TX, TY, TW = M, Inches(2.5), Inches(11.4)
tbl = s.shapes.add_table(len(rows) + 1, 6, TX, TY, TW, Inches(5.4)).table
tbl.columns[0].width = Inches(3.9)
for c in range(1, 6):
    tbl.columns[c].width = Inches(1.5)
for c, h in enumerate(head):
    cell = tbl.cell(0, c); cell.text = ''
    p = cell.text_frame.paragraphs[0]; p.alignment = PP_ALIGN.CENTER if c else PP_ALIGN.LEFT
    r = p.add_run(); r.text = h
    r.font.size = Pt(13); r.font.bold = True; r.font.name = SANS
    r.font.color.rgb = WHITE if c == 5 else INK
    cell.fill.solid(); cell.fill.fore_color.rgb = INK if c == 5 else CARD
for i, row in enumerate(rows, 1):
    for c, v in enumerate(row):
        cell = tbl.cell(i, c); cell.text = ''
        p = cell.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.CENTER
        r = p.add_run(); r.text = v
        r.font.size = Pt(13 if c == 0 else (15 if v in '+–' else 12))
        r.font.name = SANS
        r.font.bold = (c == 5)
        r.font.color.rgb = GREEN if (c == 5 and v == '+') else (
            RGBColor(0xB0, 0xB8, 0xC0) if v == '–' else BODY)
        cell.fill.solid()
        cell.fill.fore_color.rgb = RGBColor(0xEC, 0xF3, 0xEF) if c == 5 else WHITE

RX2 = M + TW + Inches(0.6)
RW2 = W - RX2 - M
card(s, RX2, Inches(2.5), RW2, Inches(2.6), fill=CARD_AM, edge=EDGE_AM, width=Pt(1.4))
label(s, RX2 + Inches(0.4), Inches(2.8), Inches(6), 'НЕРОЗВ’ЯЗАНЕ ЗАВДАННЯ')
text(s, RX2 + Inches(0.4), Inches(3.3), RW2 - Inches(0.8), Inches(1.7),
     ['Формування керувальних дій за умов тимчасової втрати видимості контрольної '
      'точки, коли покадрове виявлення не дає цілі. Жоден із аналогів не змінює '
      'внеску джерел інформації залежно від видимості.'], size=15, line=1.2)

card(s, RX2, Inches(5.4), RW2, Inches(2.5))
label(s, RX2 + Inches(0.4), Inches(5.7), Inches(7), 'ЩО РОБИТЬ СЕРЕДОВИЩЕ ДИНАМІЧНИМ', color=BODY)
bullets(s, RX2 + Inches(0.4), Inches(6.2), RW2 - Inches(0.8), Inches(1.7), [
    'рухома камера, якою керує сам агент',
    'змінне освітлення й погода на 19 трасах',
    'змінний вигляд апарата — 26 їздових тварин',
    'змінна швидкість руху',
], size=14, gap=4)

card(s, RX2, Inches(8.2), RW2, Inches(2.2), fill=CARD_PK, edge=RGBColor(0xE0, 0xB4, 0xB4))
label(s, RX2 + Inches(0.4), Inches(8.5), Inches(6), 'ПЕРЕШКОДИ', color=RGBColor(0xA8, 0x3A, 0x3A))
text(s, RX2 + Inches(0.4), Inches(9.0), RW2 - Inches(0.8), Inches(1.4),
     ['Елементи рельєфу, споруди на маршруті та інші контрольні точки у кадрі, '
      'які не є поточною ціллю — саме тому виявлення виконано у двокласовій '
      'постановці.'], size=14, line=1.2)

# ─── 4 · вирішення задачі ─────────────────────────────────────────────────
s = new()
heading(s, 'Вирішення задачі')
BW = (W - 2 * M - Inches(1.05)) / 2
for i, (ttl, txt, fill, edge, col) in enumerate([
    ('ДАНО', 'Растрові кадри 1920×1072 із закодованою телеметрією: 103 заїзди, '
             '198 507 кадрів, 404 095 тактів, 2 год 34 хв польоту, з них 1 год 03 хв '
             'під керуванням оператора. 1 241 розмічений кадр для виявлення.',
     CARD, EDGE, AMBER),
    ('ЗНАЙТИ', 'Метод формування послідовності керувальних дій автономного агента '
               'на основі поєднання візуальних ознак і телеметрії за умов тимчасової '
               'втрати видимості контрольних точок маршруту.', CARD, EDGE, AMBER),
]):
    x = M + i * (BW + Inches(1.05))
    card(s, x, Inches(2.2), BW, Inches(2.5), fill=fill, edge=edge)
    label(s, x + Inches(0.4), Inches(2.5), Inches(4), ttl, color=col)
    text(s, x + Inches(0.4), Inches(3.0), BW - Inches(0.8), Inches(1.5), [txt],
         size=15, line=1.2)

card(s, M, Inches(5.0), W - 2 * M, Inches(3.0), fill=CARD_PU,
     edge=RGBColor(0xB8, 0xAE, 0xE0), width=Pt(1.4))
label(s, M + Inches(0.4), Inches(5.3), Inches(4), 'РІШЕННЯ', color=PURPLE)
text(s, M + Inches(0.4), Inches(5.8), Inches(8.6), Inches(2.0), [
    ('Методи', {'bold': True, 'size': 15, 'color': PURPLE}),
    'Двокласове виявлення контрольних точок (YOLO11n)',
    'Клонування поведінки з прогнозуванням послідовності дій, горизонт 8',
    'Поєднання візуальних ознак і телеметрії зі зміною внеску за видимістю',
    'Часове усереднення прогнозів · DAgger · детерміноване керування швидкістю',
], size=14, spacing=4)
text(s, M + Inches(9.6), Inches(5.8), Inches(8.6), Inches(2.0), [
    ('Засоби', {'bold': True, 'size': 15, 'color': PURPLE}),
    'Python · PyTorch · Ultralytics YOLO',
    'Захоплення екрана: PipeWire / xdg-desktop-portal',
    'Подання вводу: evdev / uinput, 0,1253° на відлік',
    'Доповнення середовища: Lua',
], size=14, spacing=4)

card(s, M, Inches(8.3), W - 2 * M, Inches(2.1), fill=CARD_GR,
     edge=RGBColor(0xA7, 0xD3, 0xC2), width=Pt(1.4))
label(s, M + Inches(0.4), Inches(8.6), Inches(4), 'РЕЗУЛЬТАТ', color=GREEN)
text(s, M + Inches(0.4), Inches(9.1), W - 2 * M - Inches(0.8), Inches(1.2),
     ['Програмна система візуально керованої навігації, яка формує послідовність '
      'керувальних дій у реальному часі (43,7 Гц на одному споживчому графічному '
      'процесорі) і дає змогу досліджувати проходження маршруту за різних умов '
      'видимості контрольних точок.'], size=15, line=1.2)

prs.save(DST)
print('part 2 ok, slides:', len(prs.slides._sldIdLst))
