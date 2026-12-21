"""PNG layout and dated plots for the two Treasury reports."""
from __future__ import annotations

import datetime as dt
import hashlib
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH = 1440
MARGIN = 48
FONT_ROOT = Path("/usr/share/fonts/opentype/noto")
REGULAR = FONT_ROOT / "NotoSansCJK-Regular.ttc"
BOLD = FONT_ROOT / "NotoSansCJK-Bold.ttc"
if not REGULAR.is_file() and Path(r"C:\Windows\Fonts\malgun.ttf").is_file():
    REGULAR = Path(r"C:\Windows\Fonts\malgun.ttf")
    BOLD = Path(r"C:\Windows\Fonts\malgunbd.ttf")
INK = "#172638"
MUTED = "#53677B"
NAVY = "#17364E"
BLUE = "#17618A"
RED = "#B54539"
GREEN = "#16735E"
BG = "#F0F4F7"
WHITE = "#FFFFFF"
LINE = "#DFE7EC"

class Page:
    def __init__(self):
        self.image = Image.new("RGB", (WIDTH, 5600), BG)
        self.draw = ImageDraw.Draw(self.image)
        self.fonts = {}
        self.y = 48

    def font(self, size, bold=False):
        key = (size, bold)
        if key not in self.fonts:
            # The Noto Sans CJK collection index 1 is the Korean face.
            font_path = str(BOLD if bold else REGULAR)
            try:
                self.fonts[key] = ImageFont.truetype(font_path, size, index=1)
            except OSError:
                self.fonts[key] = ImageFont.truetype(font_path, size, index=0)
        return self.fonts[key]

    def text(self, x, y, value, size=32, color=INK, bold=False):
        self.draw.text((x, y), str(value), font=self.font(size, bold),
                       fill=color, anchor="lt")

    def width(self, value, size, bold=False):
        return self.draw.textlength(value, font=self.font(size, bold))

    def wrap(self, value, maxwidth, size, bold=False):
        # Character-safe fallback also wraps Korean text without spaces.
        lines = []
        for paragraph in str(value).splitlines() or [""]:
            line = ""
            for ch in paragraph:
                if line and self.width(line+ch, size, bold) > maxwidth:
                    lines.append(line.rstrip())
                    line = ch.lstrip()
                else:
                    line += ch
            if line or not paragraph:
                lines.append(line.rstrip())
        return lines

    def para(self, value, size=31, color=INK, bold=False, indent=0, gap=10):
        lines = self.wrap(value, WIDTH-2*MARGIN-indent, size, bold)
        for line in lines:
            self.text(MARGIN+indent, self.y, line, size, color, bold)
            self.y += size+15
        self.y += gap

    def card(self, title, message, subline):
        x = MARGIN
        width = WIDTH-2*MARGIN
        lines = self.wrap(message, width-64, 39, True)
        sub = self.wrap(subline, width-64, 30)
        h = 58+len(lines)*54+len(sub)*45+30
        self.draw.rounded_rectangle((x,self.y,x+width,self.y+h),radius=24,fill=WHITE)
        self.draw.rounded_rectangle((x,self.y,x+10,self.y+h),radius=5,fill=BLUE)
        self.text(x+32,self.y+24,title,26,BLUE,True)
        yy=self.y+62
        for line in lines:
            self.text(x+32,yy,line,39,NAVY,True); yy+=54
        for line in sub:
            self.text(x+32,yy,line,30,MUTED); yy+=45
        self.y += h+22

    def table(self, headers, widths, rows, *, size=30):
        if sum(widths) != WIDTH-2*MARGIN:
            raise ValueError("bad table width")
        x=MARGIN
        y=self.y
        self.draw.rounded_rectangle((x,y,WIDTH-MARGIN,y+52),radius=9,fill=NAVY)
        xx=x
        for h,w in zip(headers,widths):
            self.text(xx+12,y+10,h,25,WHITE,True)
            xx+=w
        y+=52
        for index,row in enumerate(rows):
            cells=[]
            for cell,w in zip(row,widths):
                # Cell is list of (text, color, bold) triples.
                lines=[]
                for value,color,bold in cell:
                    lines.extend((line,color,bold) for line in self.wrap(value,w-24,size,bold))
                cells.append(lines)
            h=max(len(c) for c in cells)*(size+13)+24
            self.draw.rectangle((x,y,WIDTH-MARGIN,y+h),fill=WHITE if index%2==0 else "#E7EEF3")
            xx=x
            for cell,w in zip(cells,widths):
                yy=y+12
                for line,color,bold in cell:
                    self.text(xx+12,yy,line,size,color,bold)
                    yy+=size+13
                xx+=w
            y+=h
        self.y=y+14

    def finish(self, path):
        height=self.y+48
        if height > self.image.height or WIDTH + height > 10000:
            raise RuntimeError("Image exceeds safe Telegram dimensions")
        cropped=self.image.crop((0,0,WIDTH,height))
        path=Path(path)
        path.parent.mkdir(parents=True,exist_ok=True)
        cropped.save(path,format="PNG",optimize=True)
        if path.stat().st_size>9_500_000:
            raise RuntimeError("Image exceeds safe Telegram size")
        return {"width":WIDTH,"height":height,"bytes":path.stat().st_size,
                "sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"format":"PNG"}


def dated_values(rows, key, *, start=None, end=None):
    """Normalize dates and preserve empty/conflicting observations as gaps."""
    by_day = {}
    for row in rows or ():
        try:
            date = dt.date.fromisoformat(row["date"]).isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        if (start and date < start) or (end and date > end):
            continue
        raw = row.get(key)
        try:
            value = float(raw) if raw is not None and not isinstance(raw, bool) else None
        except (ValueError, TypeError):
            value = None
        if value is not None and not math.isfinite(value):
            value = None
        if date in by_day and by_day[date] != value:
            value = None
        by_day[date] = value
    return sorted(by_day.items())


def matches_endpoint(series, date, value):
    try:
        return bool(series and series[-1][0] == date and
                    math.isclose(series[-1][1], float(value), rel_tol=1e-9, abs_tol=1e-7))
    except (TypeError, ValueError):
        return False


def monthly_date_ticks(first_day, last_day):
    """Return evenly spaced monthly calendar labels bounded by the data window."""
    if last_day <= first_day:
        return [first_day]
    month_span = (last_day.year - first_day.year) * 12 + last_day.month - first_day.month
    step = max(1, math.ceil(month_span / 6))
    ticks = [first_day]
    for offset in range(step, month_span, step):
        month_index = first_day.year * 12 + first_day.month - 1 + offset
        year, month_zero = divmod(month_index, 12)
        month = month_zero + 1
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
        last_date_in_month = (dt.date(next_year, next_month, 1) - dt.timedelta(days=1)).day
        tick = dt.date(year, month, min(first_day.day, last_date_in_month))
        if first_day < tick < last_day:
            ticks.append(tick)
    ticks.append(last_day)
    return ticks


def trend_plot(page, box, series, *, gap_days=4, precision=2, zero=False,
               monthly_ticks=False):
    """Plot dated measurements, breaking the line at missing days or long gaps."""
    x0, y0, x1, y1 = box
    page.draw.rounded_rectangle(box, radius=12, fill="#F4F7FA")
    points = [(date, value) for _, observations in series for date, value in observations
              if value is not None]
    if not points:
        page.text(x0 + 20, y0 + 20, "확인된 관측 이력 없음", 25, MUTED)
        return

    dates = [dt.date.fromisoformat(date) for _, observations in series for date, _ in observations]
    first_day, last_day = min(dates), max(dates)
    days = max((last_day - first_day).days, 1)
    values = [value for _, value in points]
    if zero:
        values.append(0)
    low, high = min(values), max(values)
    pad = max((high - low) * 0.14, abs(high) * 0.003, 0.2 if precision == 0 else 0.01)
    low -= pad
    high += pad
    labels = [high, (low + high) / 2, low]
    format_value = lambda value: f"{value:,.{precision}f}"
    xa = x0 + 20 + max(page.width(format_value(value), 22) for value in labels)
    xb, ya, yb = x1 - 20, y0 + 15, y1 - 38

    tick_days = monthly_date_ticks(first_day, last_day) if monthly_ticks else [first_day, last_day]

    def y(value):
        return yb - (value - low) / (high - low) * (yb - ya)

    for value in labels:
        py = y(value)
        page.draw.line((xa, py, xb, py), fill=LINE, width=2)
        page.text(x0 + 7, py - 11, format_value(value), 22, MUTED)
    if monthly_ticks:
        for day in tick_days:
            px = xa + (day - first_day).days / days * (xb - xa)
            page.draw.line((px, ya, px, yb), fill="#E8EEF3", width=1)
    if zero:
        page.draw.line((xa, y(0), xb, y(0)), fill="#879DAE", width=3)

    for color, observations in series:
        previous = None
        for date, value in observations:
            if value is None:
                previous = None
                continue
            day = dt.date.fromisoformat(date)
            px = xa + (day - first_day).days / days * (xb - xa)
            py = y(value)
            if previous and (day - previous[0]).days <= gap_days:
                page.draw.line((previous[1], previous[2], px, py), fill=color, width=5)
            page.draw.ellipse((px - 3, py - 3, px + 3, py + 3), fill=color)
            previous = (day, px, py)
        if previous and previous[0] == last_day:
            _, px, py = previous
            page.draw.ellipse((px - 7, py - 7, px + 7, py + 7), fill=WHITE, outline=color, width=4)

    if monthly_ticks:
        for index, day in enumerate(tick_days):
            label = day.strftime("%m/%d")
            label_width = page.width(label, 23)
            px = xa + (day - first_day).days / days * (xb - xa)
            if index == 0:
                label_x = xa
            elif index == len(tick_days) - 1:
                label_x = xb - label_width
            else:
                label_x = px - label_width / 2
            page.text(label_x, y1 - 31, label, 23, MUTED)
    else:
        page.text(xa, y1 - 31, first_day.strftime("%m/%d"), 23, MUTED)
        if last_day != first_day:
            last_label = last_day.strftime("%m/%d")
            page.text(xb - page.width(last_label, 23), y1 - 31, last_label, 23, MUTED)

