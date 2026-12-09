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


def render(report: str, output_dir: Path, prefix: str = 'epoch_ai_dc_execution') -> list[Path]:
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


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--report', type=Path, default=Path('out/epoch_ai_dc_execution_alert.txt'))
    ap.add_argument('--output-dir', type=Path, default=Path('out/epoch_images'))
    args=ap.parse_args()
    for p in render(args.report.read_text(encoding='utf-8'), args.output_dir):
        print(p)


if __name__ == '__main__':
    main()
