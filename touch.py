# touch.py - CST816-family touchscreen for LILYGO T-Display-S3 Touch
from machine import Pin, I2C
import time
from display import WIDTH, HEIGHT, FLIP

class Touch:
    def __init__(self, sda=18, scl=17, irq=16, reset=21,
                 address=0x15, freq=400000):
        self.address = address
        self.i2c = I2C(0, sda=Pin(sda), scl=Pin(scl), freq=freq)
        self.irq = Pin(irq, Pin.IN, Pin.PULL_UP)
        self.reset_pin = Pin(reset, Pin.OUT)
        self.reset()
        try:  # stop the CST816 auto-sleeping (ignored if unsupported)
            self.i2c.writeto_mem(address, 0xFE, b'\x01')
        except OSError:
            pass

    def reset(self):
        self.reset_pin.value(0)
        time.sleep_ms(10)
        self.reset_pin.value(1)
        time.sleep_ms(80)

    def get_touch(self):
        try:
            data = self.i2c.readfrom_mem(self.address, 0x01, 6)
            fingers = data[1] & 0x0F
            if fingers == 0:
                return None
            x = ((data[2] & 0x0F) << 8) | data[3]
            y = ((data[4] & 0x0F) << 8) | data[5]
            if x == 4095 or y == 4095:
                return None
            # panel is portrait (170x320); convert to landscape screen coords
            if FLIP:
                sx, sy = WIDTH - 1 - y, x
            else:
                sx, sy = y, HEIGHT - 1 - x
            sx = max(0, min(WIDTH - 1, sx))
            sy = max(0, min(HEIGHT - 1, sy))
            return sx, sy, fingers, data[0]
        except OSError:
            return None

    def touched(self):
        return self.irq.value() == 0
