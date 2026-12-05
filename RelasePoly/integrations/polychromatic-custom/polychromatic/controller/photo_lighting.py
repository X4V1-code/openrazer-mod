"""Read OpenRazer lighting settings and recolour the lit parts of a product photo."""
import colorsys
import time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PyQt6.QtGui import QImage, QPixmap
from openrazer.client import DeviceManager

_reader = ThreadPoolExecutor(max_workers=1)


def read_zones(kind):
    name = 'BlackWidow V4 Pro' if kind == 'keyboard' else 'Basilisk V3 Pro 35K'
    device = next(d for d in DeviceManager().devices if name in d.name)
    def read(zone, brightness):
        return zone.effect, tuple(zone.colors), zone.wave_dir, brightness / 100
    main = read(device.fx, device.brightness)
    zones = [main]
    if kind == 'mouse':
        for zone in (device.fx.misc.scroll_wheel, device.fx.misc.logo):
            try:
                zones.append(read(zone, zone.brightness))
            except Exception:
                zones.append(main)
    return zones


class PhotoLighting:
    def __init__(self, pixmap, kind):
        self.kind = kind
        image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        pixels = image.constBits().asstring(image.sizeInBytes())
        self.frame = np.frombuffer(pixels, dtype=np.uint8).reshape(image.height(), image.width(), 4).copy()
        rgb = self.frame[:,:,:3]
        low = rgb.min(axis=2)
        intensity = rgb.max(axis=2) - low
        mask = (intensity > 14) & (self.frame[:,:,3] > 0)
        if kind == 'keyboard':
            mask[:250] = False
            mask[596:] = False
            mask[:,:158] = False
            mask[:,1318:] = False
        y,x = np.where(mask)
        zone = np.zeros(len(x),dtype=int)
        if kind == 'mouse':
            zone[(x>157)&(x<187)&(y>70)&(y<125)] = 1
            zone[(x>147)&(x<200)&(y>209)&(y<250)] = 2
        self.parts = []
        for i in range(3 if kind=='mouse' else 1):
            yy,xx=y[zone==i],x[zone==i]
            self.parts.append((yy,xx,low[yy,xx,None],intensity[yy,xx,None]))
        self.future=None
        self.next_poll=0
        self.zones=[]
        self.trigger=None

    def render(self, item):
        now=time.monotonic()
        if self.future and self.future.done():
            try:
                self.zones=self.future.result()
            except Exception:
                self.zones=[]
            self.future=None
        if now>=self.next_poll and self.future is None:
            self.future=_reader.submit(read_zones,self.kind)
            self.next_poll=now+3
        if not self.zones:
            return
        for (effect,colors,direction,brightness),(y,x,base,strength) in zip(self.zones,self.parts):
            color=np.array((colors or (0,255,0))[:3])/255
            level=brightness
            if effect in ('wave','wheel','spectrum'):
                pos=(x if self.kind=='keyboard' else y)/(900 if self.kind=='keyboard' else 230)
                hue=now/7 + (pos*(1 if direction==2 else -1) if effect!='spectrum' else 0)
                palette=np.array([colorsys.hsv_to_rgb(i/96,1,1) for i in range(96)])
                color=palette[np.asarray(hue*96,dtype=int)%96]
            elif effect.startswith('breath') or effect=='pulsate':
                phase=now/3
                level*=.5-.5*np.cos(phase*2*np.pi)
                count={'breathDual':2,'breathTriple':3}.get(effect,1)
                idx=int(phase)%count
                if effect=='breathRandom':color=np.array(colorsys.hsv_to_rgb(int(phase)*.618%1,1,1))
                elif len(colors)>=3*count:color=np.array(colors[idx*3:idx*3+3])/255
            elif effect.startswith('ripple') or effect=='reactive':
                level=0
                if self.trigger:
                    stamp,cx,cy=self.trigger
                    age=now-stamp
                    if age<1.6:
                        distance=np.hypot(x-cx,y-cy)
                        radius=age*620 if effect.startswith('ripple') else 0
                        level=brightness*np.maximum(0,1-abs(distance-radius)/80)[:,None]*(1-age/1.6)
                        if 'Random' in effect:color=np.array(colorsys.hsv_to_rgb(stamp*.618%1,1,1))
            elif effect=='blinking':level*=int(now*2)%2
            elif effect not in ('static','on'):level=0
            self.frame[y,x,:3]=np.clip(base+strength*color*level,0,255)
        h,w=self.frame.shape[:2]
        image=QImage(self.frame.data,w,h,self.frame.strides[0],QImage.Format.Format_RGBA8888)
        item.setPixmap(QPixmap.fromImage(image))
