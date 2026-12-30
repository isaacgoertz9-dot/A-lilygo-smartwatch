# main.py - LILYGO T-Display-S3 Touch smartwatch
# Files: display.py, gfx.py, net.py, touch.py
import time, gc, random, sys, json
import machine, esp32
from machine import Pin, RTC, ADC
from display import WatchDisplay, WIDTH, HEIGHT
from touch import Touch
from gfx import draw_wifi_icon, draw_weather_icon, wmo_to_condition
from net import wifi_scan, wifi_connect, wifi_is_connected, fetch_weather, sync_ntp

rtc = RTC()
display = WatchDisplay()
touch = Touch()
btn_a = Pin(0, Pin.IN, Pin.PULL_UP)    # BOOT: back
btn_b = Pin(14, Pin.IN, Pin.PULL_UP)   # apps / main action

BLACK, WHITE, RED, GREEN, BLUE = 0x0000, 0xFFFF, 0xF800, 0x07E0, 0x001F
CYAN, YELLOW, ORANGE, PURPLE = 0x07FF, 0xFFE0, 0xFD20, 0x801F
GREY, DKGREY, MAGENTA = 0x8410, 0x4208, 0xF81F
P = {"WHITE":WHITE, "BLACK":BLACK, "YELLOW":YELLOW, "RED":RED, "GREEN":GREEN,
     "GREY":GREY, "DKGREY":DKGREY, "LTGREY":0xC618, "GOLD":YELLOW,
     "SKYBLUE":0x867D, "SNOW":0xEFFF, "LTBLUE":0xAEDC}

THEMES = [("CLASSIC",BLACK), ("RED",0x8000), ("ORANGE",0xA280), ("GREEN",0x03E0),
          ("BLUE",0x0010), ("PURPLE",0x4010)]
LEVELS = [0.1, 0.3, 0.5, 0.8, 1.0]
KEYSETS = ["abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
           "1234567890!@#$%^&*()-_=+[]{}.,", "?/\\:;'\"<>|`~"]
def load(name, default):
    try:
        with open(name) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default

def save(name, data):
    try:
        with open(name, "w") as f:
            json.dump(data, f)
    except OSError as e:
        print("Save failed:", e)

cfg = load("settings.json", {"theme":0, "bright":2, "h24":True, "best":0})

page = "HOME"
hot = []                      # touch buttons on the current screen
sw_start, sw_total = None, 0
timer_set, timer_left, timer_end, alarm = 300, 300, None, False
bird_y, bird_v, pipes, score, state = 80, 0, [], 0, "ready"
expr, fresh = "", False
networks, ssid, password, keyset, message = [], "", "", 0, ""
edit = [12, 0]
weather, forecast, last_weather, synced = None, [], None, False
battery, last_battery = 0, 0
last_input, dimmed = time.ticks_ms(), False

# ---------- drawing helpers ----------
def text(s, x, y, scale=2, colour=WHITE):
    display.set_pen(colour)
    display.text(s, x, y, scale)

def center(s, y, scale=2, colour=WHITE):
    text(s, (WIDTH - display.measure_text(s, scale)) // 2, y, scale, colour)

def button(label, x, y, w, h, action, colour=DKGREY, fg=WHITE, scale=2):
    display.set_pen(colour)
    display.rectangle(x + 2, y + 2, w - 4, h - 4)
    text(label, x + (w - len(label) * 8 * scale) // 2, y + (h - 8 * scale) // 2, scale, fg)
    hot.append((x, y, w, h, action))

CARD = 0x2145

def card(x, y, w, h):
    display.set_pen(CARD)
    display.rectangle(x + 4, y, w - 8, h)
    display.rectangle(x, y + 4, w, h - 8)
    for cx in (x + 4, x + w - 5):
        for cy in (y + 4, y + h - 5):
            display.circle(cx, cy, 4)

def chip(x, y):
    display.set_pen(0xC618)                       # metal pins
    for i in range(4):
        display.rectangle(x + 4 + i * 6, y, 3, 26)
    for i in range(3):
        display.rectangle(x, y + 6 + i * 6, 32, 3)
    display.set_pen(BLACK)                        # chip body
    display.rectangle(x + 2, y + 2, 28, 22)
    text("ESP", x + 4, y + 4, 1)
    text("32", x + 8, y + 14, 1, CYAN)

def header(title, colour):
    button("<", 0, 0, 44, 32, back)
    center(title, 8, 2, colour)

def go(name):
    global page, edit, message, velocity, target
    velocity, target = 0, None
    if name in ("APPS", "SETTINGS"):
        scroll[name] = bottom() if name == "SETTINGS" else 0
    page, message = name, ""
    display.set_backlight(1.0 if name == "LIGHT" else LEVELS[cfg["bright"]])
    if name == "TIME":
        t = rtc.datetime()
        edit = [t[4], t[5]]
    elif name == "DATE":
        t = rtc.datetime()
        edit = [t[0], t[1], t[2]]
    elif name == "FLAPPY":
        reset_bird()
    elif name == "WIFI":
        scan()
    elif name == "WEATHER" and weather is None:
        sync_now()

def back():
    if page != "HOME":
        go("HOME")     # one step: straight to the clock

def busy(s):
    display.set_pen(BLACK)
    display.rectangle(40, 60, 240, 50)
    center(s, 77, 2, CYAN)
    display.update()

# ---------- actions ----------
def refresh_weather():
    global weather, forecast, last_weather
    if not wifi_is_connected():
        return
    if not asleep and page == "WEATHER":
        busy("UPDATING...")
    last_weather = time.ticks_ms()
    gc.collect()
    w, f = fetch_weather(rtc, wmo_to_condition)
    if w and w["temp_c"] is not None:
        weather, forecast = w, f

def scan():
    global networks, message
    busy("SCANNING...")
    scroll["WIFI"] = 0
    networks, err = wifi_scan()
    message = err or ("" if networks else "No networks found")

def pick(name):
    global ssid, password, keyset
    ssid, password, keyset = name, "", 0
    go("PASSWORD")

def type_key(c):
    global password
    password = password[:-1] if c is None else (password + c)[:63]

def next_keys():
    global keyset
    keyset = (keyset + 1) % len(KEYSETS)

def connect():
    global message, synced, last_weather
    busy("CONNECTING...")
    if wifi_connect(ssid, password, rtc) == "CONNECTED":
        save("wifi.json", {"ssid":ssid, "password":password})
        synced, last_weather = True, None
        go("HOME")
    else:
        message = "FAILED - check password"

def auto_connect():
    saved = load("wifi.json", None)
    if saved:
        try:
            import network
            wlan = network.WLAN(network.STA_IF)
            wlan.active(True)
            wlan.connect(saved["ssid"], saved["password"])
        except OSError as e:
            print("WiFi:", e)

radio_since, last_sync, net_ok, asleep = None, None, False, False
wifi_pages = ("WIFI", "PASSWORD")

def radio_on():
    global radio_since, last_sync
    last_sync = radio_since = time.ticks_ms()
    auto_connect()

def radio_off():
    global radio_since, synced
    radio_since, synced = None, False
    try:
        import network
        wlan = network.WLAN(network.STA_IF)
        if wlan.active():
            wlan.active(False)
    except OSError as e:
        print("WiFi:", e)

def sync_now():
    global last_weather
    last_weather = None
    if not wifi_is_connected():
        radio_on()

def toggle_sw():
    global sw_start, sw_total
    if sw_start is None:
        sw_start = time.ticks_ms()
    else:
        sw_total += time.ticks_diff(time.ticks_ms(), sw_start)
        sw_start = None

def reset_sw():
    global sw_start, sw_total
    sw_start, sw_total = None, 0

def add_time(sec):
    global timer_set, timer_left, alarm
    if timer_end is None:
        timer_set = max(10, min(5999, timer_left + sec))
        timer_left, alarm = timer_set, False

def toggle_timer():
    global timer_end, timer_left, alarm
    if alarm:
        reset_timer()
    elif timer_end is None:
        timer_end = time.ticks_add(time.ticks_ms(), timer_left * 1000)
    else:
        timer_end = None

def reset_timer():
    global timer_end, timer_left, alarm
    timer_end, timer_left, alarm = None, timer_set, False

def calc(key):
    global expr, fresh
    if key == "C":
        expr = ""
    elif key == "DEL":
        expr = "" if expr == "ERROR" else expr[:-1]
    elif key == "=":
        try:
            if "**" in expr:
                raise ValueError
            v = eval(expr, {"__builtins__":{}}, {})
            if abs(v) > 999999999:
                raise ValueError
            expr = str(int(v)) if int(v) == v else "{:.6g}".format(v)
        except Exception:
            expr = "ERROR"
        fresh = True
        return
    elif len(expr) < 30:
        if expr == "ERROR" or (fresh and key not in "+-*/"):
            expr = ""
        expr += key
    fresh = False

def reset_bird():
    global bird_y, bird_v, pipes, score, state
    bird_y, bird_v, score, state = 80, 0, 0, "ready"
    pipes = [[WIDTH, random.randint(45, 90), False], [WIDTH + 170, random.randint(45, 90), False]]

def flap():
    global bird_v, state
    if state == "over":
        reset_bird()
    else:
        bird_v, state = -3.2, "play"

def step_bird():
    global bird_y, bird_v, score, state
    bird_v += 0.25
    bird_y += bird_v
    for p in pipes:
        p[0] -= 3
        if p[0] < -24:
            p[0], p[1], p[2] = WIDTH, random.randint(45, 90), False
        if not p[2] and p[0] + 24 < 40:
            score, p[2] = score + 1, True
        if p[0] < 52 and p[0] + 24 > 40 and (bird_y < p[1] or bird_y + 12 > p[1] + 55):
            state = "over"
    if bird_y < 32 or bird_y > HEIGHT - 12:
        state = "over"
    if state == "over" and score > cfg["best"]:
        cfg["best"] = score
        save("settings.json", cfg)

def change(key, value):
    cfg[key] = value
    save("settings.json", cfg)
    if key == "bright":
        display.set_backlight(LEVELS[value])

def bump(i, d):
    low, size = {2:((0,24), (0,60)), 3:((2024,77), (1,12), (1,31))}[len(edit)][i]
    edit[i] = low + (edit[i] - low + d) % size

def save_clock():
    t = list(rtc.datetime())
    if page == "TIME":
        t[4], t[5], t[6] = edit[0], edit[1], 0
    else:
        y, m, d = edit
        last = [31, 29 if y % 4 == 0 else 28, 31,30,31,30,31,31,30,31,30,31][m-1]
        t[0], t[1], t[2] = y, m, min(d, last)
        t[3] = time.localtime(time.mktime((y, m, t[2], 0, 0, 0, 0, 0)))[6]
    rtc.datetime(tuple(t))
    back()

# ---------- screens ----------
ROW = 50
scroll = {"APPS":0, "SETTINGS":0, "WIFI":0}
velocity = 0

def bottom():
    return 6 * ROW - (HEIGHT - 36)    # end of the Settings list

def scroll_to(value):
    count = {"APPS":6, "SETTINGS":6, "WIFI":len(networks)}[page]
    limit = max(0, count * ROW - (HEIGHT - 36))
    scroll[page] = max(0, min(limit, int(value)))

def listing(title, items, colour):
    for i, (label, tint, action) in enumerate(items):
        y = 38 + i * ROW - scroll[page]
        if y <= -ROW or y >= HEIGHT:
            continue
        # rows narrow toward the top and bottom, like a watch crown list
        inset = min(36, abs(y + 22 - 102) // 3)
        x, w = 8 + inset, 304 - 2 * inset
        display.set_pen(DKGREY)
        display.circle(x + 22, y + 22, 22)
        display.circle(x + w - 22, y + 22, 22)
        display.rectangle(x + 22, y, w - 44, 45)
        display.set_pen(tint)
        display.circle(x + 22, y + 22, 15)
        text(label[0], x + 15, y + 15)
        text(label[:(w - 60) // 16], x + 46, y + 15)
        top = max(34, y)
        if y + ROW > top:
            hot.append((x, top, w, min(HEIGHT, y + ROW) - top, action))
    display.set_pen(BLACK)
    display.rectangle(0, 0, WIDTH, 33)     # header covers rows behind it
    header(title, colour)
    total = len(items) * ROW
    if total > HEIGHT - 36:                # scroll bar
        size = (HEIGHT - 36) ** 2 // total
        display.set_pen(GREY)
        display.rectangle(316, 36 + scroll[page] * (HEIGHT - 36) // total, 3, size)

def draw():
    hot.clear()
    display.set_pen(THEMES[cfg["theme"]][1] if page == "HOME" else WHITE if page == "LIGHT" else BLACK)
    display.clear()
    if page == "HOME":
        t = rtc.datetime()
        h = t[4] if cfg["h24"] else (t[4] % 12 or 12)
        display.set_pen(DKGREY)
        display.rectangle(0, 0, WIDTH, 32)
        chip(3, 3)
        P["CARD"] = DKGREY
        draw_weather_icon(display, P, weather["condition"] if weather else "CLOUDY", 48, 16, 20)
        text("{:.0f}C".format(weather["temp_c"]) if weather else "--C", 68, 9)
        draw_wifi_icon(display, P, 246, 6, net_ok, 16)    # last sync worked
        if volts is not None:
            usb = volts > 4.30       # higher than a full cell: on USB power
            text("USB" if usb else "{}%".format(battery), 272, 6, 1,
                 CYAN if usb else GREEN if battery > 20 else RED)
            text("{:.2f}V".format(volts), 272, 19, 1, GREY)
        center("{:02d}:{:02d}:{:02d}".format(h, t[5], t[6]), 60, 5)
        if not cfg["h24"]:
            center("AM" if t[4] < 12 else "PM", 108, 2, GREY)
        center("{:02d}/{:02d}/{}".format(t[2], t[1], t[0]), 132, 2, GREY)
        if timer_end is not None:
            center("TIMER {}:{:02d}".format(*divmod(timer_left, 60)), 156, 1, YELLOW)
        hot.append((0, 0, 110, 36, lambda: go("WEATHER")))
        hot.append((0, 40, WIDTH, 90, lambda: change("h24", not cfg["h24"])))
    elif page == "APPS":
        listing("APPS", [(n, c, lambda n=n: go(n)) for n, c in
                (("WEATHER",BLUE), ("STOPWATCH",0xA280), ("TIMER",PURPLE),
                 ("FLAPPY",0x03E0), ("CALC",0x0410), ("SETTINGS",GREY))], CYAN)
    elif page == "SETTINGS":
        listing("SETTINGS", [(n, c, lambda n=n: go(n)) for n, c in
                (("TIME",0xA280), ("DATE",RED), ("THEME",PURPLE),
                 ("BRIGHT",0x8400), ("LIGHT",GREY), ("WIFI",BLUE))], MAGENTA)
    elif page == "WEATHER":
        header("WATERLOO", CYAN)
        button("SYNC", 250, 0, 70, 32, sync_now, scale=1)
        if weather:
            P["CARD"] = CARD
            card(2, 34, 316, 60)
            draw_weather_icon(display, P, weather["condition"], 36, 64, 32)
            text("{:.0f}C".format(weather["temp_c"]), 70, 48, 4)
            text(weather["condition_text"][:16], 184, 48, 1)
            if weather["feels_like_c"] is not None:
                text("Feels {:.0f}C".format(weather["feels_like_c"]), 184, 62, 1, GREY)
            if weather["wind_kph"] is not None:
                text("Wind {:.0f} km/h".format(weather["wind_kph"]), 184, 76, 1, GREY)
            for i, (hour, temp, cond) in enumerate(forecast[1:5]):
                x = i * 80
                card(x + 2, 97, 76, 72)
                text("{:02d}:00".format(hour), x + 20, 101, 1, GREY)
                draw_weather_icon(display, P, cond, x + 40, 131, 24)
                t = "--" if temp is None else "{:.0f}C".format(temp)
                text(t, x + 40 - len(t) * 8, 151)
        else:
            center("No data - connect Wi-Fi", 85, 1, GREY)
    elif page == "STOPWATCH":
        header("STOPWATCH", ORANGE)
        ms = sw_total + (0 if sw_start is None else time.ticks_diff(time.ticks_ms(), sw_start))
        center("{:02d}:{:02d}.{:02d}".format(ms // 60000, ms // 1000 % 60, ms // 10 % 100), 55, 5)
        button("START" if sw_start is None else "STOP", 0, 110, 160, 58, toggle_sw,
               0x03E0 if sw_start is None else 0x8000)
        button("RESET", 160, 110, 160, 58, reset_sw)
    elif page == "TIMER":
        header("TIMER", PURPLE)
        center("{:02d}:{:02d}".format(*divmod(timer_left, 60)), 36, 5, RED if alarm else WHITE)
        for i, (label, sec) in enumerate((("-1m",-60), ("+10s",10), ("+1m",60), ("+5m",300))):
            button(label, i * 80, 80, 80, 40, lambda s=sec: add_time(s))
        label = "DISMISS" if alarm else "PAUSE" if timer_end is not None else "START"
        button(label, 0, 122, 200, 46, toggle_timer, 0x8000 if alarm else 0x03E0)
        button("RESET", 200, 122, 120, 46, reset_timer)
    elif page == "CALC":
        button("<", 0, 0, 44, 32, back)
        text(expr[-16:] or "0", 52, 8, 2, RED if expr == "ERROR" else WHITE)
        for i, k in enumerate(("7","8","9","/","C", "4","5","6","*","DEL",
                               "1","2","3","-","(", "0",".","=","+",")")):
            button(k, (i % 5) * 64, 34 + (i // 5) * 34, 64, 34, lambda k=k: calc(k),
                   0x0410 if k == "=" else DKGREY)
    elif page == "FLAPPY":
        display.set_pen(GREEN)
        for x, gap, _ in pipes:
            display.rectangle(x, 32, 24, gap - 32)
            display.rectangle(x, gap + 55, 24, HEIGHT - gap - 55)
        display.set_pen(YELLOW)
        display.rectangle(40, int(bird_y), 12, 12)
        button("<", 0, 0, 44, 32, back)
        text("{}   BEST {}".format(score, cfg["best"]), 60, 8)
        if state != "play":
            center("TAP TO FLY" if state == "ready" else "GAME OVER", 90, 3,
                   WHITE if state == "ready" else RED)
    elif page in ("TIME", "DATE"):
        header("SET " + page, YELLOW)
        w = 260 // len(edit)
        for i, v in enumerate(edit):
            x = 30 + i * w
            button("+", x, 34, w, 36, lambda i=i: bump(i, 1))
            text("{:02d}".format(v), x + (w - len("{:02d}".format(v)) * 24) // 2, 76, 3)
            button("-", x, 104, w, 36, lambda i=i: bump(i, -1))
        button("SAVE", 100, 138, 120, 32, save_clock, 0x03E0)
    elif page == "THEME":
        header("THEME", MAGENTA)
        for i, (name, colour) in enumerate(THEMES):
            button(("*" if i == cfg["theme"] else "") + name, (i % 2) * 160, 36 + (i // 2) * 44,
                   160, 44, lambda i=i: change("theme", i), colour or DKGREY)
    elif page == "BRIGHT":
        header("BRIGHTNESS", YELLOW)
        center("LEVEL {}".format(cfg["bright"] + 1), 50, 3)
        button("-", 0, 100, 160, 60, lambda: change("bright", max(0, cfg["bright"] - 1)), scale=4)
        button("+", 160, 100, 160, 60, lambda: change("bright", min(4, cfg["bright"] + 1)), scale=4)
    elif page == "LIGHT":
        center("Tap to exit", 150, 1, BLACK)
        hot.append((0, 0, WIDTH, HEIGHT, back))
    elif page == "WIFI":
        listing("WI-FI", [(n, BLUE, lambda n=n: pick(n)) for n in networks], CYAN)
        button("SCAN", 250, 0, 70, 32, scan, scale=1)
        if message:
            center(message[:38], 80, 1, GREY)
    elif page == "PASSWORD":
        button("<", 0, 0, 44, 30, back)
        text(message or ssid[:30], 50, 4, 1, RED if message else GREY)
        text(password[-30:] or "password", 50, 17, 1, WHITE if password else GREY)
        for i, c in enumerate(KEYSETS[keyset]):
            button(c, (i % 10) * 32, 32 + (i // 10) * 34, 32, 34, lambda c=c: type_key(c))
        for i, (label, fn) in enumerate((("MODE", next_keys), ("SPACE", lambda: type_key(" ")),
                                         ("DEL", lambda: type_key(None)), ("OK", connect))):
            button(label, i * 80, 134, 80, 36, fn, 0x03E0 if label == "OK" else 0x0410)

# ---------- input ----------
origin, last_xy = None, (0, 0)
held_a = held_b = False

def wake():
    global last_input, dimmed, asleep, drawn
    last_input = time.ticks_ms()
    machine.freq(160000000)
    if asleep:
        asleep, dimmed, drawn = False, False, None
        display.wake(LEVELS[cfg["bright"]])
        return True
    if dimmed:
        dimmed = False
        display.set_backlight(LEVELS[cfg["bright"]])
        return True      # this touch only woke the screen
    return False

drag_from, dragging, prev_y = 0, False, 0
misses, hint, drawn = 0, None, None
pressed, side = 0, False

target, amount, shown, way = None, 0.0, "HOME", 1   # pull animation state

def start_peek(name):
    global target, page
    display.snapshot()
    here, page = page, name
    if name in ("APPS", "SETTINGS"):
        scroll[name] = bottom() if name == "SETTINGS" else 0
    draw()
    display.stash()
    page, target = here, name

def finish_peek(open_it):
    global target, amount, shown
    name, p = target, amount
    end = 1.0 if open_it else 0.0
    begun = time.ticks_ms()
    t = 0.0
    while t < 1.0:           # about a third of a second, easing to a stop
        t = min(1.0, time.ticks_diff(time.ticks_ms(), begun) / 320)
        display.peek(p + (end - p) * (1 - (1 - t) ** 3), way, side)
    target, amount = None, 0.0
    if open_it:
        go(name)
        shown = name
    else:
        display.restore()

def pull(dx, dy):
    # which screen this drag leads to, and how far the finger has pulled
    if abs(dy) <= abs(dx):          # sideways: swipe right goes back
        if page != "HOME" and dx > 0:
            return "HOME", dx
        return None, 0
    if page == "HOME":
        return ("APPS", -dy) if dy < 0 else ("SETTINGS", dy)
    if page == "APPS" and drag_from <= 0 and dy > 0:
        return "HOME", dy
    if page == "SETTINGS" and drag_from >= bottom() and dy < 0:
        return "HOME", -dy
    return None, 0

def touch_action():
    global origin, last_xy, drag_from, dragging, prev_y, velocity, misses, hint, amount, way, pressed, side
    p = touch.get_touch()
    if p is not None:
        misses = 0
        last_xy = (p[0], p[1])
        if origin is None:
            if wake():
                origin = False
                return
            origin, pressed = last_xy, time.ticks_ms()
            prev_y, drag_from = p[1], scroll.get(page, 0)
            dragging = abs(velocity) > 3     # touching a moving list only stops it
            velocity = 0
            if page == "FLAPPY" and p[1] > 32:
                flap()
                origin = False
        elif origin:
            dx, dy = p[0] - origin[0], p[1] - origin[1]
            name, dist = pull(dx, dy)
            if target or (name and dist > 10 and not dragging):
                dragging = True
                if not target:
                    side = abs(dx) > abs(dy)
                    way = 1 if (dx if side else dy) > 0 else -1
                    start_peek(name)
                travel, span = (dx, WIDTH) if side else (dy, HEIGHT)
                amount = max(0.0, min(1.0, travel * way / span))
                display.peek(amount, way, side)
            elif page in scroll and (dragging or (abs(dy) > 10 and abs(dy) > abs(dx))):
                dragging = True
                scroll_to(drag_from - dy)
                velocity, prev_y = prev_y - p[1], p[1]
        return
    if origin is None:
        return
    misses += 1
    if misses < 2:           # ignore a single dropped reading mid-swipe
        return
    global drawn
    start, origin, drawn = origin, None, None
    if not start:
        return
    x, y = last_xy
    dx, dy = x - start[0], y - start[1]
    if target:
        # a fast flick counts even if it did not travel far
        quick = time.ticks_diff(time.ticks_ms(), pressed) < 450 and (dx if side else dy) * way > 14
        finish_peek(quick or amount >= 0.22)
        return
    if dragging:
        return
    velocity = 0
    if max(abs(dx), abs(dy)) > 22:
        name, dist = pull(dx, dy)
        if name and (page == "HOME" or dist > 25):   # quick flick
            side = abs(dx) > abs(dy)
            way = 1 if (dx if side else dy) > 0 else -1
            start_peek(name)
            amount = min(1.0, dist / (WIDTH if side else HEIGHT))
            finish_peek(True)
        return
    for bx, by, w, h, action in hot:
        if bx <= start[0] < bx + w and by <= start[1] < by + h:
            action()
            break

def glide():
    global velocity
    if page not in scroll:
        velocity = 0
    elif origin is None and velocity:
        scroll_to(scroll[page] + velocity)
        velocity = int(velocity * 0.85)

def button_action():
    global held_a, held_b
    a, b = btn_a.value() == 0, btn_b.value() == 0
    new_a, new_b = a and not held_a, b and not held_b
    held_a, held_b = a, b
    global drawn
    if new_a or new_b:
        drawn = None
    if (new_a or new_b) and wake():
        return
    if new_a:
        back()
    if new_b:
        action = {"HOME":lambda: go("APPS"), "TIMER":toggle_timer,
                  "STOPWATCH":toggle_sw, "FLAPPY":flap}.get(page)
        if action:
            action()

# ---------- main loop ----------
BATTERY_CAL = 1.000   # multimeter volts / volts shown on the watch
# resting voltage -> percent for a single LiPo cell
CURVE = ((3.30,0), (3.60,5), (3.70,12), (3.75,22), (3.80,40), (3.85,52),
         (3.90,62), (3.95,70), (4.00,77), (4.10,90), (4.18,100))
adc = ADC(Pin(4))
adc.atten(ADC.ATTN_11DB)
volts = None

def percent(v):
    if v <= CURVE[0][0]:
        return 0
    for (v0, p0), (v1, p1) in zip(CURVE, CURVE[1:]):
        if v <= v1:
            return int(p0 + (p1 - p0) * (v - v0) / (v1 - v0) + 0.5)
    return 100

def battery_read():
    global battery, volts
    try:
        samples = sorted(adc.read_uv() for _ in range(32))
        v = sum(samples[8:24]) / 16 * 2 / 1000000 * BATTERY_CAL   # drop outliers
        # smooth small wobbles, but follow a big jump (plug in / unplug) at once
        volts = v if volts is None or abs(v - volts) > 0.15 else volts * 0.8 + v * 0.2
        battery = percent(volts)
    except Exception as e:
        print("Battery:", e)

def tick():
    global timer_left, timer_end, alarm, last_battery, synced, dimmed, asleep, net_ok
    now = time.ticks_ms()
    if timer_end is not None:
        remaining = time.ticks_diff(timer_end, now)
        timer_left = max(0, (remaining + 999) // 1000)
        if remaining <= 0:
            timer_end, alarm = None, True
            wake()
            go("TIMER")
    if time.ticks_diff(now, last_battery) > 5000:
        battery_read()
        last_battery = now
    busy_wifi = page in wifi_pages
    if not busy_wifi and radio_since is None and (
            last_sync is None or time.ticks_diff(now, last_sync) > 1800000):
        radio_on()                              # every 30 minutes
    if wifi_is_connected():
        if not synced:
            synced = sync_ntp(rtc)
        refresh_weather()
        net_ok = True
        if not busy_wifi:
            radio_off()
    elif not busy_wifi:
        if radio_since is None:
            radio_off()                         # e.g. left on after a scan
        elif time.ticks_diff(now, radio_since) > 20000:
            net_ok = False
            radio_off()
    idle = time.ticks_diff(now, last_input)
    if idle > 3000 and page != "FLAPPY":
        machine.freq(80000000)
    if page not in ("FLAPPY", "LIGHT") and not alarm and not asleep:
        if idle > 25000:
            asleep = True
            display.sleep()
        elif idle > 12000 and not dimmed:
            dimmed = True
            display.set_backlight(0.05)
    if page == "FLAPPY" and state == "play":
        step_bird()

def doze():
    global origin, held_a, held_b
    # light sleep drops the USB link, so stay awake for a minute after boot
    if radio_since is None and time.ticks_ms() > 60000:
        esp32.wake_on_ext0(Pin(16, Pin.IN, Pin.PULL_UP), esp32.WAKEUP_ALL_LOW)
        machine.lightsleep(300)
        touched = machine.wake_reason() == machine.PIN_WAKE
    else:
        time.sleep_ms(100)
        touched = False
    a, b = btn_a.value() == 0, btn_b.value() == 0
    if touched or a or b or touch.get_touch() is not None:
        wake()
        origin, held_a, held_b = False, a, b   # this press only wakes

def slide_direction(old, new):
    depth = {"HOME":0, "APPS":1}
    if depth.get(new, 2) <= depth.get(old, 2):
        return "right"
    return {"APPS":"up", "SETTINGS":"down"}.get(new, "left")

def loop():
    global hint, drawn, shown
    battery_read()
    while True:
        try:
            if asleep:
                tick()
                if asleep:
                    doze()
                continue
            touch_action()
            button_action()
            glide()
            if target:               # preview card is on screen
                time.sleep_ms(5)
                continue
            tick()
            moved = page != shown
            # the clock only needs redrawing once a second; skipping the rest
            # lets the touchscreen be read much more often
            state_now = (page, rtc.datetime()[6])
            still = page not in ("FLAPPY", "STOPWATCH") and not alarm and not velocity
            if not moved and still and (origin or state_now == drawn):
                time.sleep_ms(20)
                continue
            drawn = state_now
            if moved:
                display.snapshot()
            draw()
            if alarm and time.ticks_ms() // 400 % 2:
                display.set_backlight(0.1)
            elif alarm:
                display.set_backlight(1.0)
            if moved:
                display.slide(hint or slide_direction(shown, page))
                shown = page
            else:
                display.update()
            hint = None
            time.sleep_ms(10)
        except Exception as e:
            sys.print_exception(e)
            time.sleep_ms(1000)

loop()
