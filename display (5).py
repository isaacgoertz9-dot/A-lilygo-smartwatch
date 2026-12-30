# display.py - T-Display-S3: ST7789, 170x320, 8-bit parallel bus, landscape
# Draws into a RAM framebuffer, then update() sends it (no flicker).
import time, array, framebuf, micropython
from machine import Pin, PWM

WIDTH = 320
HEIGHT = 170
FLIP = False   # set True if the picture is upside down (touch follows it)

# Data pins D0..D7 are GPIO 39-42 and 45-48; WR is GPIO 8
_table = array.array('I', [0] * 256)
for _v in range(256):
    for _bit, _gpio in enumerate((39, 40, 41, 42, 45, 46, 47, 48)):
        if _v & (1 << _bit):
            _table[_v] |= 1 << (_gpio - 32)

@micropython.viper
def _byte(v: int, table):
    t = ptr32(table)
    w_set = ptr32(0x60004008)
    w_clr = ptr32(0x6000400C)
    d_set = ptr32(0x60004014)
    d_clr = ptr32(0x60004018)
    w_clr[0] = 0x100
    d_clr[0] = 0x1E780
    d_set[0] = t[v]
    w_set[0] = 0x100

@micropython.viper
def _pixels(buf, start: int, end: int, table):
    p = ptr8(buf)
    t = ptr32(table)
    w_set = ptr32(0x60004008)
    w_clr = ptr32(0x6000400C)
    d_set = ptr32(0x60004014)
    d_clr = ptr32(0x60004018)
    i = start
    while i < end:
        # framebuf is little-endian, the panel wants the high byte first
        w_clr[0] = 0x100
        d_clr[0] = 0x1E780
        d_set[0] = t[p[i + 1]]
        w_set[0] = 0x100
        w_clr[0] = 0x100
        d_clr[0] = 0x1E780
        d_set[0] = t[p[i]]
        w_set[0] = 0x100
        i += 2


@micropython.viper
def _compose(dst, card, under, cfg):
    # cfg: x0, y0, width, height, xstep, ystep, card light, slide offset
    d = ptr16(dst)
    a = ptr16(card)
    b = ptr16(under)
    k = ptr32(cfg)
    x0 = k[0]
    y0 = k[1]
    w = k[2]
    h = k[3]
    xs = k[4]
    ys = k[5]
    light = k[6]
    off = k[7]
    offx = k[8]
    y = 0
    while y < 170:
        sy = y - off                  # row of the screen that is leaving
        cy = y - y0
        x = 0
        while x < 320:
            sx = x - offx
            cx = x - x0
            if sy >= 0 and sy < 170 and sx >= 0 and sx < 320:  # leaving screen
                d[y * 320 + x] = b[sy * 320 + sx]
            elif cx >= 0 and cx < w and cy >= 0 and cy < h:
                c = a[((cy * ys) >> 8) * 320 + ((cx * xs) >> 8)]
                r = ((c >> 11) * light) >> 5
                g = (((c >> 5) & 63) * light) >> 5
                bl = ((c & 31) * light) >> 5
                d[y * 320 + x] = (r << 11) | (g << 5) | bl
            else:
                d[y * 320 + x] = 0
            x += 1
        y += 1

class WatchDisplay:
    def __init__(self):
        Pin(15, Pin.OUT, value=1)          # LCD power (needed on battery)
        self.bl = PWM(Pin(38), freq=1000)
        self.set_backlight(0)

        self.buf = bytearray(WIDTH * HEIGHT * 2)
        self.fb = framebuf.FrameBuffer(self.buf, WIDTH, HEIGHT, framebuf.RGB565)
        self.old = bytearray(WIDTH * HEIGHT * 2)
        self.top = bytearray(WIDTH * HEIGHT * 2)
        self.cfg = array.array('i', [0] * 9)
        self.pen = 0xFFFF

        for n in (39, 40, 41, 42, 45, 46, 47, 48):
            Pin(n, Pin.OUT, value=0)
        Pin(8, Pin.OUT, value=1)           # WR
        Pin(9, Pin.OUT, value=1)           # RD (unused, held high)
        self.dc = Pin(7, Pin.OUT, value=1)
        Pin(6, Pin.OUT, value=0)           # CS, always selected
        rst = Pin(5, Pin.OUT, value=1)
        time.sleep_ms(10); rst(0); time.sleep_ms(20); rst(1); time.sleep_ms(120)

        self._cmd(0x01); time.sleep_ms(150)            # software reset
        self._cmd(0x11); time.sleep_ms(120)            # sleep out
        self._cmd(0x3A, b'\x55')                       # 16-bit colour
        self._cmd(0x36, b'\xA0' if FLIP else b'\x60')  # landscape
        self._cmd(0x21)                                # IPS inversion
        self._cmd(0x13)
        self._cmd(0x29)                                # display on
        self.update()
        self.set_backlight(0.5)

    def _cmd(self, cmd, data=b''):
        self.dc(0)
        _byte(cmd, _table)
        self.dc(1)
        for b in data:
            _byte(b, _table)

    def _start_frame(self):
        self._cmd(0x2A, b'\x00\x00\x01\x3F')   # columns 0-319
        self._cmd(0x2B, b'\x00\x23\x00\xCC')   # rows 35-204
        self._cmd(0x2C)

    def update(self):
        self._start_frame()
        _pixels(self.buf, 0, len(self.buf), _table)

    def snapshot(self):
        # keep the screen being left, before the next one is drawn
        self.old[:] = self.buf

    def sleep(self):
        self.bl.deinit()                 # backlight fully off
        Pin(38, Pin.OUT, value=0)
        self._cmd(0x10)                  # panel sleep

    def wake(self, level):
        self._cmd(0x11)
        time.sleep_ms(120)
        self.update()
        self.bl = PWM(Pin(38), freq=1000)
        self.set_backlight(level)

    def stash(self):
        # keep the screen just drawn, to show on the preview card
        self.top[:] = self.buf

    def restore(self):
        self.buf[:] = self.old
        self.update()

    def peek(self, p, sign, side=False):
        # old screen slides away (sign 1: down, -1: up) while the new one,
        # underneath, grows from small and dark to full size and bright
        w = int(WIDTH * (0.82 + 0.18 * p))
        h = int(HEIGHT * (0.82 + 0.18 * p))
        c = self.cfg
        c[0], c[1], c[2], c[3] = (WIDTH - w) // 2, (HEIGHT - h) // 2, w, h
        c[4], c[5] = (WIDTH << 8) // w, (HEIGHT << 8) // h
        c[6] = int(8 + 24 * p)
        c[7] = 0 if side else sign * int(HEIGHT * p)
        c[8] = sign * int(WIDTH * p) if side else 0
        _compose(self.buf, self.top, self.old, c)
        self.update()

    def slide(self, direction, duration=220):
        # direction is the way the picture moves: up, down, left or right
        old, new = self.old, self.buf
        row = WIDTH * 2
        size = row * HEIGHT
        vertical = direction in ('up', 'down')
        span = HEIGHT if vertical else WIDTH
        start = time.ticks_ms()
        while True:
            t = min(1.0, time.ticks_diff(time.ticks_ms(), start) / duration)
            n = int(span * (1 - (1 - t) ** 3))    # ease out
            self._start_frame()
            if direction == 'up':
                _pixels(old, n * row, size, _table)
                _pixels(new, 0, n * row, _table)
            elif direction == 'down':
                _pixels(new, size - n * row, size, _table)
                _pixels(old, 0, size - n * row, _table)
            else:
                k = n * 2
                for a in range(0, size, row):
                    if direction == 'left':
                        _pixels(old, a + k, a + row, _table)
                        _pixels(new, a, a + k, _table)
                    else:
                        _pixels(new, a + row - k, a + row, _table)
                        _pixels(old, a, a + row - k, _table)
            if t >= 1.0:
                break

    def create_pen(self, r, g, b):
        return ((int(r) & 0xF8) << 8) | ((int(g) & 0xFC) << 3) | (int(b) >> 3)

    def set_pen(self, colour):
        self.pen = int(colour) & 0xFFFF

    def clear(self):
        self.fb.fill(self.pen)

    def rectangle(self, x, y, w, h):
        self.fb.fill_rect(int(x), int(y), int(w), int(h), self.pen)

    def pixel(self, x, y):
        self.fb.pixel(int(x), int(y), self.pen)

    def circle(self, x, y, radius):
        r = int(radius)
        self.fb.ellipse(int(x), int(y), r, r, self.pen, True)

    def line(self, x1, y1, x2, y2):
        self.fb.line(int(x1), int(y1), int(x2), int(y2), self.pen)

    def text(self, message, x, y, scale=1):
        s = str(message)
        k = max(1, int(scale))
        x, y = int(x), int(y)
        if not s:
            return
        if k == 1:
            self.fb.text(s, x, y, self.pen)
            return
        w = len(s) * 8
        mono = framebuf.FrameBuffer(bytearray(len(s) * 8), w, 8, framebuf.MONO_HLSB)
        mono.text(s, 0, 0, 1)
        for row in range(8):
            for col in range(w):
                if mono.pixel(col, row):
                    self.fb.fill_rect(x + col * k, y + row * k, k, k, self.pen)

    def measure_text(self, message, scale=1):
        return len(str(message)) * 8 * int(scale)

    def get_bounds(self):
        return WIDTH, HEIGHT

    def set_backlight(self, level):
        level = max(0.0, min(1.0, float(level)))
        self.bl.duty_u16(int(level * 65535))
