# gfx.py
import math

def draw_wifi_icon(display, pins, cx, ty, connected, size=18):
    """Draw a clean wifi icon. cx=centre x, ty=top y, size=height."""
    col = pins["GREEN"] if connected else pins["RED"]
    s = size
    display.set_pen(col)
    # dot at bottom centre
    display.circle(cx, ty + s, 2)
    # 3 arcs as thick horizontal bars, each centred and progressively wider
    # inner arc
    ih = s // 3
    iw = s // 2
    display.rectangle(cx - iw // 2, ty + ih * 2 - 2, iw, 3)
    # middle arc
    mw = s
    display.rectangle(cx - mw // 2, ty + ih - 2, mw, 3)
    # outer arc
    ow = s + s // 2
    display.rectangle(cx - ow // 2, ty - 2, ow, 3)


def wmo_to_condition(code):
    """Map WMO weather interpretation code to (CONDITION, text)."""
    if code == 0:
        return "SUNNY", "Clear Sky"
    elif code in (1, 2):
        return "PARTLY_CLOUDY", "Partly Cloudy"
    elif code == 3:
        return "CLOUDY", "Overcast"
    elif code in (45, 48):
        return "FOGGY", "Foggy"
    elif code in (51, 53, 55, 56, 57, 61, 63):
        return "RAINY", "Light Rain"
    elif code in (65, 66, 67, 80, 81, 82):
        return "RAINY", "Heavy Rain"
    elif code in (71, 73, 75, 77, 85, 86):
        return "SNOWY", "Snowing"
    elif code in (95, 96, 99):
        return "STORMY", "Thunderstorm"
    else:
        return "CLOUDY", "Cloudy"

# -------------------------------------------------------
# Weather icon drawing (pixel-art style, centred)
# -------------------------------------------------------

def draw_weather_icon(display, pins, condition, cx, cy, size=40):
    """Draw a weather icon centred at (cx, cy)."""
    r = size // 2

    if condition in ("MOON", "NIGHT_CLOUDY"):
        display.set_pen(pins["GOLD"])
        display.circle(cx, cy - 2, r - 3)
        display.set_pen(pins["CARD"])          # bite out a crescent
        display.circle(cx + r // 2, cy - r // 2, r - 3)
        if condition == "NIGHT_CLOUDY":
            display.set_pen(pins["LTGREY"])
            display.circle(cx, cy + r // 3, r // 2)
            display.circle(cx + r // 2, cy + r // 2, r // 3)
            display.rectangle(cx - r // 2, cy + r // 2, r, r // 3 + 1)

    elif condition == "SUNNY":
        # Sun circle
        display.set_pen(pins["GOLD"])
        display.circle(cx, cy, r - 4)
        # Rays
        display.set_pen(pins["YELLOW"])
        for ang_deg in range(0, 360, 45):
            import math
            a = ang_deg * 3.14159 / 180
            x1 = int(cx + (r - 2) * math.cos(a))
            y1 = int(cy + (r - 2) * math.sin(a))
            x2 = int(cx + (r + 6) * math.cos(a))
            y2 = int(cy + (r + 6) * math.sin(a))
            display.line(x1, y1, x2, y2)

    elif condition == "PARTLY_CLOUDY":
        import math
        # Small sun behind
        display.set_pen(pins["GOLD"])
        display.circle(cx - r // 4, cy - r // 4, r // 2)
        # Cloud body
        display.set_pen(pins["WHITE"])
        display.circle(cx, cy + r // 5, r // 2)
        display.circle(cx + r // 3, cy + r // 5, r // 3)
        display.circle(cx - r // 3, cy + r // 5, r // 3)
        display.rectangle(cx - r // 2, cy + r // 5, r, r // 2)

    elif condition == "CLOUDY":
        display.set_pen(pins["LTGREY"])
        display.circle(cx - r // 4, cy, r // 2)
        display.circle(cx + r // 4, cy, r // 3)
        display.rectangle(cx - r // 2, cy, r, r // 2)
        display.set_pen(pins["WHITE"])
        display.circle(cx - r // 4, cy - r // 5, r // 2)
        display.circle(cx + r // 4, cy - r // 5, r // 3)
        display.rectangle(cx - r // 2, cy - r // 5, r, r // 2)

    elif condition == "RAINY":
        # Cloud
        display.set_pen(pins["GREY"])
        display.circle(cx - r // 4, cy - r // 4, r // 2)
        display.circle(cx + r // 4, cy - r // 4, r // 3)
        display.rectangle(cx - r // 2, cy - r // 4, r, r // 2)
        # Raindrops
        display.set_pen(pins["SKYBLUE"])
        for dx in (-r // 3, 0, r // 3):
            display.line(cx + dx, cy + r // 3, cx + dx - 3, cy + r // 3 + 8)

    elif condition == "SNOWY":
        # Cloud
        display.set_pen(pins["LTGREY"])
        display.circle(cx - r // 4, cy - r // 4, r // 2)
        display.circle(cx + r // 4, cy - r // 4, r // 3)
        display.rectangle(cx - r // 2, cy - r // 4, r, r // 2)
        # Snowflakes
        display.set_pen(pins["SNOW"])
        a = max(2, r // 5)
        for dx in (-r // 2 - 1, 0, r // 2 + 1):
            sx, sy = cx + dx, cy + r // 2
            display.line(sx - a, sy, sx + a, sy)
            display.line(sx, sy - a, sx, sy + a)

    elif condition == "FOGGY":
        display.set_pen(pins["LTGREY"])
        for dy in (-r // 2, 0, r // 2):
            display.rectangle(cx - r, cy + dy - 1, r * 2, 3)

    elif condition == "STORMY":
        # Dark cloud
        display.set_pen(pins["GREY"])
        display.circle(cx - r // 4, cy - r // 4, r // 2)
        display.circle(cx + r // 4, cy - r // 4, r // 3)
        display.rectangle(cx - r // 2, cy - r // 4, r, r // 2)
        # Lightning bolt
        display.set_pen(pins["YELLOW"])
        display.line(cx + 4, cy + r // 4, cx - 4, cy + r // 2)
        display.line(cx - 4, cy + r // 2, cx + 4, cy + r // 2)
        display.line(cx + 4, cy + r // 2, cx - 8, cy + r)

    elif condition == "WINDY":
        display.set_pen(pins["LTBLUE"])
        for dy in (-r // 3, 0, r // 3):
            display.line(cx - r, cy + dy, cx + r, cy + dy)
        display.set_pen(pins["WHITE"])
        display.circle(cx + r - 5, cy - r // 3, 5)

    else:  # UNKNOWN / fallback
        display.set_pen(pins["GREY"])
        display.circle(cx, cy, r - 4)
        display.set_pen(pins["WHITE"])
        display.text("?", cx - 5, cy - 8, scale=3)

# -------------------------------------------------------
# Initial Setup
# -------------------------------------------------------

