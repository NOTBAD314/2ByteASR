"""Draw an original looping alpine driving scene. No user media or network."""
from __future__ import annotations

import math
import random
import subprocess
from pathlib import Path
from threading import Timer

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[3] / 'tmp/astra-bunny-huazi/footage'
FPS, PERIOD = 24, 20
W, H, SKY = 1280, 720, 301


def gradient():
    canvas = Image.new('RGB', (W, H))
    draw = ImageDraw.Draw(canvas)
    for y in range(SKY + 1):
        t = y / SKY
        draw.line((0, y, W, y), tuple(round(a + t*(b-a)) for a, b in zip((58, 137, 193), (255, 225, 178))))
    for r, colour in [(76, '#ffe6ae'), (64, '#fff2c4')]:
        draw.ellipse((906-r, 126-r, 906+r, 126+r), colour)
    return canvas


def pine(draw, x, y, height, shade):
    h = height
    draw.polygon([(x-h*.03, y), (x, y-h*.5), (x+h*.03, y)], '#553f48')
    for level in range(3):
        base = y-h*(.1+.21*level)
        w = h*(.22-.042*level)
        draw.polygon([(x-w, base), (x, base-h*.48), (x+w, base)], shade)
        draw.polygon([(x-w, base), (x, base-h*.48), (x-w*.22, base-h*.05)], '#337571')


def frame(background, i, busy):
    im = background.copy()
    g = ImageDraw.Draw(im)
    rng = random.Random(8642)
    angle = math.tau*i/(FPS*PERIOD)
    bend = math.sin(angle*2)
    for j in range(10):
        x = (rng.randrange(W+300) + i*.17 + 15*bend) % (W+300)-150
        y = rng.randrange(30, 140)
        for dx, r in [(-55, 16), (-18, 36), (15, 27), (50, 18)]:
            g.ellipse((x+dx-r, y+36-2*r, x+dx+r, y+36), '#ffefdb')
        g.rectangle((x-85, y+24, x+77, y+36), '#ffefdb')
    for layer, (step, shade, lit) in enumerate([(221, '#7089a5', '#b3bfcb'), (320, '#33617c', '#64859b')]):
        for n in range(-2, 9):
            x = n*step + 60*(layer+1)*bend
            y = rng.randint(90, 206)+layer*53
            b = step*.86
            g.polygon([(x-b, SKY), (x, y), (x+b, SKY)], shade)
            g.polygon([(x-b, SKY), (x, y), (x-b*.25, SKY)], lit)
            if layer == 0:
                g.polygon([(x-b*.32, y+(SKY-y)*.32), (x, y), (x+b*.34, y+(SKY-y)*.34),
                           (x+22, y+28), (x-5, y+45), (x+2, y+24)], '#f6faf9')
    g.rectangle((0, SKY, W, H), '#79ab6c')
    for j in range(85):
        x = j*20-220+170*bend
        pine(g, x, SKY+12, rng.randint(24, 84), '#194c54')
    road = H-SKY

    def center(s):
        return W/2 + 390*(1-s)**2*bend + 130*math.sin(3*angle)*math.sin(math.pi*s)

    def edge(s, factor):
        return center(s)+factor*(9+558*s), SKY+s*road

    def strip(a, b, lo, hi, colour):
        g.polygon([edge(a, lo), edge(a, hi), edge(b, hi), edge(b, lo)], colour)

    for j in range(60):
        a, b = j/60, (j+1)/60
        strip(a, b, -1.22, 1.22, '#c2a377')
        strip(a, b, -1.04, 1.04, '#f5e3cd')
        strip(a, b, -1, 1, '#41475a')
        strip(a, b, -.93, .93, '#52596a')
    phase = (i*5/FPS) % 1
    for j in range(60, -1, -1):
        s = 3/(3+j-phase)
        far = 3/(4+j-phase)
        if j % 2 == 0:
            strip(far, s, -.013, .013, '#ffe7a9')
        for sign in (-1, 1):
            if j % 2:
                strip(far, s, sign, sign*1.04, '#e65846')
            x, y = edge(s, sign*1.14)
            h = 84*s
            g.rectangle((x-10*s, y-h, x+10*s, y), '#f3e8d5')
            g.rectangle((x-10*s, y-h*.89, x+10*s, y-h*.56), '#eb644d')
            pine(g, *edge(s, sign*1.52), s*600, '#143e49')
            if busy:
                for k in range(6):
                    xx, yy = edge(s, sign*(1.24+k*.31))
                    size = 38*s
                    g.rectangle((xx-size, yy-size*4, xx+size, yy), ['#ffda45', '#ea3265', '#31bbdf'][k%3])
                    g.ellipse((xx-size, yy-size*4, xx+size, yy-size*2), '#ffffff')

    # A compact coupe seen from a chase camera.
    x = center(.69)+103*math.sin(4*angle)
    y = 555+2*math.sin(50*angle)
    g.ellipse((x-155, 585, x+155, 635), '#292c40')
    for sign in (-1, 1):
        xx = x+sign*100
        g.rounded_rectangle((xx-20, y+14, xx+20, y+68), 9, '#192339')
        g.rounded_rectangle((xx+sign*25-16, y-47, xx+sign*25+16, y-28), 6, '#be363f')
    g.rounded_rectangle((x-124, y-27, x+124, y+50), 18, '#bc3340')
    g.polygon([(x-121, y-17), (x-72, y-89), (x+72, y-89), (x+121, y-17)], '#ff6845')
    g.polygon([(x-94, y-33), (x-65, y-81), (x+65, y-81), (x+94, y-33)], '#1b354e')
    g.polygon([(x-88, y-38), (x-63, y-78), (x+54, y-78)], '#3f708b')
    g.rounded_rectangle((x-124, y-24, x+124, y+22), 10, '#f3523f')
    g.rounded_rectangle((x-117, y+31, x+117, y+49), 8, '#252c42')
    g.rectangle((x-27, y+4, x+27, y+22), '#ffe292')
    for xx in (x-82, x+82):
        g.rounded_rectangle((xx-32, y-13, xx+32, y+7), 6, '#952337')
        g.rounded_rectangle((xx-27, y-9, xx+27, y-2), 3, '#ffdfae')
    return im


def segment(busy=False):
    path = OUT / ('pattern.mp4' if busy else 'scene.mp4')
    command = ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
               '-s', '1280x720', '-r', str(FPS), '-i', '-', '-pix_fmt', 'yuv420p',
               '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-threads', '4', str(path)]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as process:
        timer = Timer(145, process.kill)
        timer.start()
        try:
            sky = gradient()
            for i in range(PERIOD*FPS):
                process.stdin.write(frame(sky, i, busy).tobytes())
            process.stdin.close()
            if process.wait(timeout=30):
                raise RuntimeError('Fixture encoding failed')
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
    return path


def loop(path, name, duration, filters=''):
    options = ['-vf', filters, '-c:v', 'libx264', '-threads', '4', '-preset', 'veryfast',
               '-crf', '18'] if filters else ['-c:v', 'copy']
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-stream_loop', str(duration//PERIOD-1),
                    '-i', str(path), *options, str(OUT / f'{name}.mp4')], check=True, timeout=60)


if __name__ == '__main__':
    OUT.mkdir(exist_ok=True, parents=True)
    source = segment()
    loop(source, 'live', 800)
    print('live ready', flush=True)
    loop(source, 'bright', 60, 'eq=brightness=0.44:saturation=0.6')
    loop(source, 'dark', 60, 'eq=brightness=-0.24:gamma=0.65')
    loop(source, 'portrait', 60, 'crop=404:720,scale=720:1280,setsar=1')
    loop(segment(True), 'busy', 60)
