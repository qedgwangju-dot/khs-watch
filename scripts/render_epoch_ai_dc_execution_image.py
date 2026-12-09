#!/usr/bin/env python3
"""Offline renderer for the Epoch AI aggregate report only. No network or Telegram."""
from __future__ import annotations
import argparse
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT, PAD = 1440, 2050, 72
BG, INK, MUTED, ACCENT = '#F2F5F9', '#17283D', '#52677E', '#144C80'


def font(size: int, bold: bool = False):
    variant = 'Bold' if bold else 'Regular'
    path = os.getenv('EPOCH_IMAGE_BOLD_FONT' if bold else 'EPOCH_IMAGE_FONT') or f'/usr/share/fonts/opentype/noto/NotoSansCJK-{variant}.ttc'
    if not Path(path).is_file():
        raise RuntimeError(f'Korean report font missing: {path}')
    return ImageFont.truetype(path, size, index=1 if path.endswith('.ttc') else 0)


def wrap(draw, text, face, max_width):
    """Measure actual glyph widths; preserve every character and long URLs."""
    if not text:
        return ['']
    lines, part = [], ''
    for char in text:
        if part and draw.textlength(part + char, font=face) > max_width:
            lines.append(part)
            part = ''
        part += char
    if part:
        lines.append(part)
    assert ''.join(lines) == text
    return lines


def _render_text_fixture(report: str, output_dir: Path, prefix: str = 'epoch_ai_dc_execution') -> list[Path]:
    """Render every nonblank report line in order, split pages before overflow."""
    if not report.strip():
        raise ValueError('Empty Epoch report')
    output_dir.mkdir(parents=True, exist_ok=True)
    for old in output_dir.glob(prefix + '_*.png'):
        old.unlink()
    header, section, body, small = font(44, True), font(36, True), font(32), font(25)
    pages, trace = [], []
    content = report.splitlines()
    title = next(line for line in content if line.strip())
    title_i = next(i for i, line in enumerate(content) if line.strip())
    title = content[title_i]
    content = content[title_i+1:]
    canvas = Image.new('RGB', (WIDTH, HEIGHT), BG)
    d = ImageDraw.Draw(canvas)

    def new_page():
        im = Image.new('RGB', (WIDTH, HEIGHT), BG)
        dr = ImageDraw.Draw(im)
        dr.rectangle((0, 0, WIDTH, 18), fill=ACCENT)
        dr.text((PAD, 45), 'EPOCH AI  /  미국 AI 데이터센터', font=small, fill=MUTED)
        yy = 101
        for line in wrap(dr, title, header, WIDTH-2*PAD):
            dr.text((PAD, yy), line, font=header, fill=INK)
            yy += 64
        dr.line((PAD, yy+12, WIDTH-PAD, yy+12), fill='#CAD5E1', width=2)
        return im, dr, yy+40

    canvas, d, y = new_page()
    for raw in content:
        if not raw.strip():
            y += 15
            continue
        is_section = raw.lstrip().startswith(('■', '▶'))
        face = section if is_section else body
        line_h = 54 if is_section else 48
        pieces = wrap(d, raw, face, WIDTH-2*PAD-26)
        for idx, piece in enumerate(pieces):
            if y + line_h > HEIGHT - 94:
                pages.append(canvas)
                canvas, d, y = new_page()
            if is_section and idx == 0:
                d.rectangle((PAD, y+7, PAD+7, y+41), fill=ACCENT)
            d.text((PAD+22, y), piece, font=face, fill=ACCENT if is_section else INK)
            y += line_h
        trace.append(''.join(pieces))
        y += 8 if is_section else 3
    pages.append(canvas)
    assert trace == [line for line in content if line.strip()], 'Report content omitted or reordered'
    files = []
    for i, im in enumerate(pages, 1):
        draw = ImageDraw.Draw(im)
        draw.line((PAD, HEIGHT-76, WIDTH-PAD, HEIGHT-76), fill='#CAD5E1', width=2)
        draw.text((PAD, HEIGHT-57), '출처: Epoch AI · IT 전력 추정치 · 공식 전원 인가 아님', font=small, fill=MUTED)
        page = f'{i} / {len(pages)}'
        draw.text((WIDTH-PAD-draw.textlength(page,font=small),HEIGHT-57),page,font=small,fill=MUTED)
        target = output_dir / f'{prefix}_{i:02d}.png'
        im.save(target, optimize=True)
        if target.stat().st_size > 9_500_000 or WIDTH+HEIGHT>10_000:
            raise RuntimeError('Telegram photo limits exceeded')
        files.append(target)
    return files


# Dashboard renderer: presentation only; never changes source or delivery state.
import re

NAVY, TEAL, ORANGE, SOFT, WHITE = '#122B45', '#087E81', '#B65B26', '#DDE7F0', '#FFFFFF'
NUM = r'[\d,]+(?:\.\d+)?'


def _dashboard(report, output_dir, prefix):
    rows = [x.strip() for x in report.splitlines() if x.strip()]
    title = rows[0]
    def take(starts):
        return next((x[len(starts):] for x in rows if x.startswith(starts)), None)
    def require(starts, pattern):
        raw = take(starts)
        m = re.match(pattern, raw or '')
        if not m:
            raise ValueError('Epoch dashboard missing or invalid: ' + starts)
        return m.groups()
    def number(s):
        return float(s.replace(',', ''))
    live, = require('• 현재 추정 IT전력: ', f'({NUM})MW
    ap=argparse.ArgumentParser()
    ap.add_argument('--report', type=Path, default=Path('out/epoch_ai_dc_execution_alert.txt'))
    ap.add_argument('--output-dir', type=Path, default=Path('out/epoch_images'))
    args=ap.parse_args()
    for p in render(args.report.read_text(encoding='utf-8'), args.output_dir):
        print(p)


if __name__ == '__main__':
    main()
)
    plan, = require('• 2030년까지 계획 IT 전력: ', f'({NUM})MW
    ap=argparse.ArgumentParser()
    ap.add_argument('--report', type=Path, default=Path('out/epoch_ai_dc_execution_alert.txt'))
    ap.add_argument('--output-dir', type=Path, default=Path('out/epoch_images'))
    args=ap.parse_args()
    for p in render(args.report.read_text(encoding='utf-8'), args.output_dir):
        print(p)


if __name__ == '__main__':
    main()
)
    gap, rest = require('• 미가동 계획량: ', f'({NUM})MW \\(({NUM})%\\)')
    ratio, = require('• 추정 가동/2030 계획 IT전력 비율: ', f'({NUM})%')
    sites, = require('• 추적 미국 AI 데이터센터: ', f'({NUM})곳
    ap=argparse.ArgumentParser()
    ap.add_argument('--report', type=Path, default=Path('out/epoch_ai_dc_execution_alert.txt'))
    ap.add_argument('--output-dir', type=Path, default=Path('out/epoch_images'))
    args=ap.parse_args()
    for p in render(args.report.read_text(encoding='utf-8'), args.output_dir):
        print(p)


if __name__ == '__main__':
    main()
)
    lv, pl, gp, rt = map(number, (live, plan, gap, ratio))
    if not (pl > 0 and lv >= 0 and gp >= 0 and 0 <= rt <= 100 and abs(lv+gp-pl) <= 2 and abs(rt-lv/pl*100) <= .15):
        raise ValueError('Epoch dashboard totals inconsistent')
    sections = {}
    key = ''
    for row in rows[1:]:
        if row.startswith(('■ ', '▶ ')):
            key = row[2:]
            sections[key] = []
        else:
            sections.setdefault(key, []).append(row)
    def group(starts):
        return next((v for k,v in sections.items() if k.startswith(starts)), [])
    def delta(label):
        value = take(label) or '이전 비교 기준 없음'
        m = re.search(rf'({NUM})→({NUM})MW', value)
        if m:
            before, after = map(number, m.groups())
            return value, before, after
        if '변화 없음' in value:
            m = re.search(rf'({NUM})MW', value)
            if m:
                a = number(m.group(1)); return value, a, a
        return value, None, None
    dl = delta('• Epoch 현재 추정 IT전력: ')
    dp = delta('• 2030 최종 계획 IT전력: ')
    for vals, actual in ((dl,lv),(dp,pl)):
        if vals[2] is not None and abs(vals[2]-actual) > 1:
            raise ValueError('Epoch dashboard comparison mismatch')
    def tone(s):
        return TEAL if '↑ 증가' in s else ORANGE if '↓ 감소' in s else MUTED
    # Never split comma-separated numeric tokens or short English names.
    def lines(draw, s, face, w):
        out, line = [], ''
        for token in re.findall(r'\S+\s*|\s+', s):
            if draw.textlength(line+token, font=face) <= w:
                line += token; continue
            if line.strip(): out.append(line.rstrip())
            line = ''
            if draw.textlength(token, font=face) > w:
                chunks = wrap(draw, token, face, w)
                out.extend(x.rstrip() for x in chunks[:-1]); line = chunks[-1]
            else: line = token.lstrip()
        if line.strip(): out.append(line.rstrip())
        return out or ['']
    output_dir.mkdir(parents=True, exist_ok=True)
    for old in output_dir.glob(prefix + '_*.png'): old.unlink()
    pages = []
    fonts = {n:font(n, b) for n,b in [(25,False),(28,False),(30,False),(32,True),(36,True),(42,True),(56,True),(66,True)]}
    class Board:
        def new(self, heading):
            self.im = Image.new('RGB',(WIDTH,HEIGHT),BG); self.d = ImageDraw.Draw(self.im)
            pages.append(self.im)
            self.d.rectangle((0,0,WIDTH,18),fill=NAVY)
            self.txt(PAD,42,'EPOCH AI  /  미국 AI 데이터센터',25,MUTED)
            self.y=98
            for t in lines(self.d,heading,fonts[42],WIDTH-2*PAD):
                self.txt(PAD,self.y,t,42,NAVY); self.y+=60
            self.y+=16
        def txt(self,x,y,s,n=30,c=INK): self.d.text((x,y),str(s),font=fonts[n],fill=c)
        def box(self,x,y,w,h,fill=WHITE): self.d.rounded_rectangle((x,y,x+w,y+h),radius=20,fill=fill)
        def ensure(self,h):
            if self.y+h > HEIGHT-100: self.new('미국 AI 데이터센터 | 상세 지표')
            if self.y+h > HEIGHT-100: raise ValueError('Epoch dashboard block too large')
        def head(self,s):
            self.ensure(220); self.txt(PAD,self.y,s,36,NAVY); self.y+=64
        def note(self,s,c=INK,n=28):
            ls=lines(self.d,s,fonts[n],WIDTH-2*PAD-48)
            h=42*len(ls)+34; self.ensure(h+10); self.box(PAD,self.y,WIDTH-2*PAD,h)
            for i,t in enumerate(ls): self.txt(PAD+24,self.y+13+i*42,t,n,c)
            self.y+=h+12
        def bar(self,x,y,w,h,f,fill):
            self.d.rounded_rectangle((x,y,x+w,y+h),radius=8,fill=SOFT)
            n=round(w*max(0,min(1,f)))
            if n>0:self.d.rounded_rectangle((x,y,x+n,y+h),radius=min(8,max(1,n//2)),fill=fill)
    b=Board(); b.new(title)
    for s in ('• 조회 ','• 비교 기준: '):
        v=take(s)
        if v: b.note(s[2:]+v,MUTED,25)
    # Two headline cards and an honest split of planned capacity.
    w=(WIDTH-2*PAD-22)//2; y=b.y; b.ensure(260); y=b.y
    for i,(label,val,dv) in enumerate((('현재 추정 IT전력',live,dl),('2030년 계획 IT전력',plan,dp))):
        x=PAD+i*(w+22); b.box(x,y,w,245); b.txt(x+24,y+20,label,32,MUTED)
        b.txt(x+24,y+67,val+' MW',56,NAVY)
        for j,t in enumerate(lines(b.d,dv[0],fonts[28],w-48)):
            b.txt(x+24,y+154+j*40,t,28,tone(dv[0]))
    b.y=y+268
    b.ensure(300); y=b.y; b.box(PAD,y,WIDTH-2*PAD,280)
    b.txt(PAD+24,y+17,'추정 가동 / 2030 계획 비율 (건설 공정률 아님)',32,MUTED)
    b.txt(PAD+24,y+62,ratio+'%',66,TEAL); b.txt(PAD+550,y+80,'추적 '+sites+'곳',36,NAVY)
    x=PAD+24; ww=WIDTH-2*PAD-48
    b.bar(x,y+165,ww,44,lv/pl,TEAL)
    b.txt(x,y+219,'현재 '+live+' MW',28,TEAL)
    txt='잔여 '+gap+' MW ('+rest+'%)'; b.txt(x+ww-b.d.textlength(txt,font=fonts[28]),y+219,txt,28,NAVY)
    b.y=y+304
    b.head('직전 중요 보고 대비 | 같은 MW 축')
    scale=max([pl,lv]+[a for _,a,z in (dl,dp) if a is not None]+[z for _,a,z in (dl,dp) if z is not None])
    for label,vals,value in (('현재 추정',dl,lv),('2030 계획',dp,pl)):
        b.ensure(160); y=b.y; b.box(PAD,y,WIDTH-2*PAD,144); b.txt(PAD+22,y+8,label,32,NAVY)
        for j,(tag,v,col) in enumerate((('이전',vals[1],MUTED),('현재',value,TEAL))):
            yy=y+56+j*40; b.txt(PAD+24,yy,tag,25,MUTED)
            if v is not None:
                b.bar(PAD+110,yy+8,WIDTH-2*PAD-350,22,v/scale,col); b.txt(WIDTH-PAD-215,yy,f'{v:,.0f} MW',25,NAVY)
            else: b.txt(PAD+110,yy,'비교 기준 없음',25,MUTED)
        b.y+=156
    b.head('이번 변화 · 투자 단계')
    flow=group('신규 투자와 기존 사업')
    extra = [r for r in flow[2:] if r.startswith(('• Census','• BNEF','• 미가동 계획 감소'))]
    for row in group('이번 변화')+[r for r in flow[2:] if r not in extra]: b.note(row.lstrip('• '),NAVY if '정정:' in row else INK)
    b.new('프로젝트별 변화와 미가동 용량')
    changes=group('개별 프로젝트 변동')
    parsed=[]; context=[]
    for row in changes:
        m=re.match(rf'• (.+?) (현재 추정|계획): (.*?)([+-]{NUM})MW(.*)
    ap=argparse.ArgumentParser()
    ap.add_argument('--report', type=Path, default=Path('out/epoch_ai_dc_execution_alert.txt'))
    ap.add_argument('--output-dir', type=Path, default=Path('out/epoch_images'))
    args=ap.parse_args()
    for p in render(args.report.read_text(encoding='utf-8'), args.output_dir):
        print(p)


if __name__ == '__main__':
    main()
,row)
        if m: parsed.append((m.group(1),m.group(2),m.group(3)+m.group(4)+'MW'+m.group(5),number(m.group(4).lstrip('+')) if not m.group(4).startswith('-') else -number(m.group(4)[1:])))
        else: context.append(row)
    if parsed:
        b.head('개별 프로젝트 변동 (100MW 이상)')
        max_delta=max(abs(v) for _,_,_,v in parsed) or 1
        for name,kind,desc,v in parsed:
            label=name+' · '+kind; ls=lines(b.d,label,fonts[32],WIDTH-2*PAD-48); ds=lines(b.d,desc,fonts[28],WIDTH-2*PAD-48)
            h=46*len(ls)+42*len(ds)+48; b.ensure(h+12); y=b.y; b.box(PAD,y,WIDTH-2*PAD,h); x=PAD+24
            for i,t in enumerate(ls): b.txt(x,y+12+46*i,t,32,NAVY)
            yy=y+12+46*len(ls)
            for i,t in enumerate(ds): b.txt(x,yy+42*i,t,28,tone(desc))
            b.bar(x,yy+42*len(ds)+3,WIDTH-2*PAD-48,16,abs(v)/max_delta,tone(desc)); b.y+=h+8
    b.head('미가동 용량 상위 프로젝트 | MW')
    ranked=[]
    for row in group('미가동 전력 상위 프로젝트'):
        m=re.match(rf'• (.+?): 현재 ({NUM})MW / 계획 ({NUM})MW → 잔여 ({NUM})MW
    ap=argparse.ArgumentParser()
    ap.add_argument('--report', type=Path, default=Path('out/epoch_ai_dc_execution_alert.txt'))
    ap.add_argument('--output-dir', type=Path, default=Path('out/epoch_images'))
    args=ap.parse_args()
    for p in render(args.report.read_text(encoding='utf-8'), args.output_dir):
        print(p)


if __name__ == '__main__':
    main()
,row)
        if not m: raise ValueError('Epoch dashboard invalid project row')
        ranked.append(m.groups())
    cap=max((number(p) for _,_,p,_ in ranked),default=1)
    b.note('청록: 현재 추정  /  연한 회색: 잔여 계획량',MUTED,25)
    for label,a,p,g in ranked:
        name,_,owner=label.partition(' · '); ls=lines(b.d,name,fonts[32],WIDTH-2*PAD-48); os_=lines(b.d,owner,fonts[25],WIDTH-2*PAD-48) if owner else []
        h=43*len(ls)+33*len(os_)+80; b.ensure(h+12); y=b.y; b.box(PAD,y,WIDTH-2*PAD,h); x=PAD+24
        for i,t in enumerate(ls): b.txt(x,y+7+i*43,t,32,NAVY)
        yy=y+7+43*len(ls)
        for i,t in enumerate(os_): b.txt(x,yy+i*33,t,25,MUTED)
        yy+=33*len(os_); b.txt(x,yy,f'현재 {a}  /  계획 {p}  /  잔여 {g} MW',28,NAVY)
        pw=max(1,round((WIDTH-2*PAD-48)*number(p)/cap)); b.bar(x,yy+40,pw,18,number(a)/number(p) if number(p) else 0,TEAL); b.y+=h+8
    b.head('해석 · 자료 범위 및 출처')
    direction=group('전력 증가·감소 방향')
    notes=['• 미가동 계획량은 착공 전/건설 중 미분리']+direction[2:]+context+extra+group('해석')+group('주의')
    # Keep every source qualification and link; remove exact repetitions only.
    for row in dict.fromkeys(notes): b.note(row.lstrip('• '),MUTED,25)
    files=[]
    for i,im in enumerate(pages,1):
        d=ImageDraw.Draw(im); d.line((PAD,HEIGHT-76,WIDTH-PAD,HEIGHT-76),fill=SOFT,width=2)
        d.text((PAD,HEIGHT-57),'출처: Epoch AI · IT전력 추정치 · 공식 전원 인가 아님',font=fonts[25],fill=MUTED)
        label=f'{i} / {len(pages)}'; d.text((WIDTH-PAD-d.textlength(label,font=fonts[25]),HEIGHT-57),label,font=fonts[25],fill=MUTED)
        p=output_dir/f'{prefix}_{i:02d}.png'; im.save(p,optimize=True)
        if p.stat().st_size>9_500_000 or WIDTH+HEIGHT>10_000: raise RuntimeError('Telegram photo limits exceeded')
        files.append(p)
    if len(files)>10: raise RuntimeError('Epoch dashboard page limit exceeded')
    return files


def render(report, output_dir, prefix='epoch_ai_dc_execution'):
    # Only the historical synthetic fixtures use the legacy generic renderer.
    # A real production report must either render visually or fail closed.
    title=next((x.strip() for x in report.splitlines() if x.strip()),'')
    if title in ('미국 AI 데이터센터 추정 IT전력 기준선','미국 AI 데이터센터 계획·가동 추정치 변화','미국 AI 데이터센터 집계 누락 정정') or '▶ 한눈에 보기' in report:
        return _dashboard(report,output_dir,prefix)
    return _render_text_fixture(report,output_dir,prefix)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--report', type=Path, default=Path('out/epoch_ai_dc_execution_alert.txt'))
    ap.add_argument('--output-dir', type=Path, default=Path('out/epoch_images'))
    args=ap.parse_args()
    for p in render(args.report.read_text(encoding='utf-8'), args.output_dir):
        print(p)


if __name__ == '__main__':
    main()
