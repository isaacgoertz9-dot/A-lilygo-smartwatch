# net.py - wifi, NTP and weather functions
import time, gc

def wifi_scan():
    networks = []
    error = ""
    try:
        import network
        wlan = network.WLAN(network.STA_IF)
        wlan.active(True)
        time.sleep(1.5)
        seen = []
        for attempt in range(3):
            try:
                nets = wlan.scan()
                for n in nets:
                    try:
                        ssid = n[0].decode("utf-8", "ignore").strip()
                    except Exception:
                        ssid = str(n[0]).strip()
                    if ssid and ssid not in seen:
                        seen.append(ssid)
                        networks.append(ssid)
                if attempt < 2:
                    time.sleep(0.5)
            except Exception:
                pass
        networks.sort()
    except Exception as e:
        error = str(e)
        networks = []
    return networks, error

def sync_ntp(rtc):
    try:
        import usocket, ustruct
        NTP_DELTA = 3155673600 if time.gmtime(0)[0] == 2000 else 2208988800
        addr = usocket.getaddrinfo("pool.ntp.org", 123)[0][-1]
        s = usocket.socket(usocket.AF_INET, usocket.SOCK_DGRAM)
        s.settimeout(5)
        msg = bytearray(48)
        msg[0] = 0x1B
        s.sendto(msg, addr)
        msg = s.recv(48)
        s.close()
        val = ustruct.unpack("!I", msg[40:44])[0]
        t = val - NTP_DELTA
        tm = time.gmtime(t)
        # Ontario DST: 2nd Sunday of March to 1st Sunday of November, 2 a.m.
        year = tm[0]
        def sunday(month, nth):
            first = time.gmtime(time.mktime((year, month, 1, 0, 0, 0, 0, 0)))[6]
            return 1 + (6 - first) % 7 + 7 * (nth - 1)
        start = time.mktime((year, 3, sunday(3, 2), 7, 0, 0, 0, 0))
        end = time.mktime((year, 11, sunday(11, 1), 6, 0, 0, 0, 0))
        tz_offset = -4 * 3600 if start <= t < end else -5 * 3600
        tm = time.gmtime(t + tz_offset)
        rtc.datetime((tm[0], tm[1], tm[2], tm[6], tm[3], tm[4], tm[5], 0))
        return True
    except Exception:
        return False

def wifi_connect(ssid, password, rtc):
    try:
        import network
        wlan = network.WLAN(network.STA_IF)
        wlan.active(True)
        if wlan.isconnected():
            wlan.disconnect()
            time.sleep(0.5)
        wlan.connect(ssid, password)
        deadline = time.ticks_add(time.ticks_ms(), 15000)
        while not wlan.isconnected():
            if time.ticks_diff(deadline, time.ticks_ms()) <= 0:
                return "FAILED"
            time.sleep(0.2)
        sync_ntp(rtc)
        return "CONNECTED"
    except Exception:
        return "FAILED"

def wifi_is_connected():
    try:
        import network
        return network.WLAN(network.STA_IF).isconnected()
    except Exception:
        return False

def icon_for(cond, is_day, wind):
    if cond in ("SUNNY", "PARTLY_CLOUDY", "CLOUDY"):
        if wind is not None and wind >= 35:    # km/h
            return "WINDY"
        if not is_day:
            return {"SUNNY":"MOON", "PARTLY_CLOUDY":"NIGHT_CLOUDY"}.get(cond, cond)
    return cond

def fetch_weather(rtc, wmo_to_condition):
    try:
        import urequests, network
        if not network.WLAN(network.STA_IF).isconnected():
            return None, []
        gc.collect()

        # Request 1: current conditions (~300 bytes)
        r = urequests.get(
            "https://api.open-meteo.com/v1/forecast"
            "?latitude=43.4668&longitude=-80.5164"
            "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m,is_day",
            timeout=15)
        d = r.json()
        r.close(); r = None
        cw     = d.get("current", {})
        temp_c = cw.get("temperature_2m", None)
        feels  = cw.get("apparent_temperature", None)
        wind   = cw.get("wind_speed_10m", None)
        wmo    = int(cw.get("weather_code", 0))
        cw_day = cw.get("is_day", 1)
        cw = None; d = None
        gc.collect()

        now = rtc.datetime()
        condition, ctext = wmo_to_condition(wmo)
        condition = icon_for(condition, cw_day, wind)
        weather_data = {
            "condition": condition, "temp_c": temp_c,
            "feels_like_c": feels, "wind_kph": wind,
            "condition_text": ctext,
            "last_updated": "{:02d}:{:02d}".format(now[4], now[5]),
            "city": "Waterloo"
        }

        # Request 2: hourly forecast (~200 bytes)
        gc.collect()
        r = urequests.get(
            "https://api.open-meteo.com/v1/forecast"
            "?latitude=43.4668&longitude=-80.5164"
            "&hourly=temperature_2m,weather_code,is_day,wind_speed_10m"
            "&forecast_hours=5",
            timeout=15)
        d = r.json()
        r.close(); r = None
        hourly = d.get("hourly", {})
        wcodes = list(hourly.get("weather_code", []))
        temps  = list(hourly.get("temperature_2m", []))
        days = list(hourly.get("is_day", []))
        winds = list(hourly.get("wind_speed_10m", []))
        hourly = None; d = None
        gc.collect()

        hourly_forecast = []
        for h in range(len(wcodes)):
            cond_h, _ = wmo_to_condition(int(wcodes[h]))
            cond_h = icon_for(cond_h, days[h] if h < len(days) else 1,
                              winds[h] if h < len(winds) else None)
            hourly_forecast.append(((now[4] + h) % 24, temps[h] if h < len(temps) else None, cond_h))
        wcodes = None; temps = None
        gc.collect()
        return weather_data, hourly_forecast

    except Exception as e:
        return {"condition": "UNKNOWN", "temp_c": None, "feels_like_c": None,
                "wind_kph": None, "condition_text": str(e)[:20],
                "last_updated": "ERR", "city": "Waterloo"}, []