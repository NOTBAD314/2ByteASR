import unittest
import os
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
from twobyteasr.caption_style.portrait_layout import SIZES, from_masks, from_snapshots
from PySide6.QtCore import QRectF
from twobyteasr.caption_style.portrait_layout import Block, Region, solve


class PortraitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_wide(self):
        faces = [Region('face', QRectF(x, 300, 160, 160)) for x in (10, 1750)]
        plan = solve((1920, 1080), '9:16', 'follow', faces, [Block('A', 1800, 120)])
        self.assertTrue(plan.ready)
        self.assertTrue(all(plan.views[0].source.contains(f.box) for f in faces))
        self.assertTrue(plan.safe.contains(plan.captions['A']))


    def test_mask(self):
        from twobyteasr.timeline.object_masks import ObjectMask, Key, Shape
        keys = (Key(0, Shape.box('rect', (.1,.1,.3,.3))),
                Key(100, Shape.box('rect', (.5,.1,.7,.3)), False))
        mask = ObjectMask('V', keys, end_ms=101)
        def at(t):
            return from_masks([('vtuber',mask)], t, (320,180))
        self.assertFalse(at(101))
        self.assertLess(at(0)[0].box.x(), at(50)[0].box.x())
        self.assertLess(at(50)[0].box.x(), at(100)[0].box.x())
        self.assertEqual(mask.keys, keys)

    def test_bilingual(self):
        def snap(key, top, locked=False):
            return SimpleNamespace(cue_id=key, text='字幕', start_ms=0, end_ms=100,
                position_locked=locked, playres_x=1920, playres_y=1080, style_recipe={},
                collision_bounds=(360,top,1200,80))
        blocks = from_snapshots([snap('a',650),snap('a#tr',750,True),snap('b',650)])
        self.assertEqual(len(blocks), 2)
        p = solve((1920,1080),'9:16','fit',[],blocks)
        self.assertTrue(p.ready,p.errors)
        self.assertAlmostEqual(p.captions['a'].center().y()/1920,740/1080)
        self.assertFalse(p.captions['a'].intersects(p.captions['b']))
        self.assertAlmostEqual(p.layers['a#tr'].top()-p.layers['a'].top(),81)
        self.assertEqual(len(p.parameters()['layers']),3)

    def test_no_space(self):
        for mode, regions in [('fit',[Region('hud',QRectF(0,0,1920,1080))]),('split',[])]:
            plan = solve((1920,1080),'16:9',mode,regions,[Block('a',240,90)])
            self.assertFalse(plan.ready)
            with self.assertRaises(ValueError):
                plan.parameters()

    def test_tracking(self):
        previous = None
        xs, ys = [], []
        for i in range(120):
            x = 700 + (-1)**i*4 + max(0,i-60)*6
            face = Region('face',QRectF(x,300,200,200))
            p = solve((1920,1080),'9:16','follow',[face],[Block('a',700,80)],previous)
            self.assertTrue(p.ready)
            self.assertTrue(p.views[0].source.contains(face.box))
            self.assertFalse(p.captions['a'].intersects(p.obstacles[0].box))
            xs.append(p.views[0].source.x())
            ys.append(p.captions['a'].y())
            previous = p
        self.assertEqual(len(set(xs[:60])),1)
        self.assertGreater(xs[-1]-xs[0],290)
        self.assertEqual(len(set(ys)),1)
        print('tracking 120 frames, static crop range',max(xs[:60])-min(xs[:60]),
              'caption y range',max(ys)-min(ys),'pan max',max(abs(a-b) for a,b in zip(xs,xs[1:])))

    def test_split_jitter(self):
        p = None
        crops = []
        for i in range(40):
            host = Region('host',QRectF(1250+(-1)**i*3,300,250,260))
            p = solve((1920,1080),'9:16','split',[host],[Block('a',900,90)],p)
            self.assertTrue(p.ready)
            self.assertTrue(p.views[-1].source.contains(host.box))
            crops.append(p.views[-1].source.getRect())
        self.assertEqual(len(set(crops)),1)
        print('40 noisy host frames, distinct crops',len(set(crops)))

    def test_dynamic_obstacle(self):
        p = None
        positions = []
        for i in range(50):
            y = 880 if i%2 else 1040
            hud = Region('hud',QRectF(0,y,1920,40))
            p = solve((1920,1080),'16:9','fit',[hud],[Block('a',900,100)],p)
            self.assertTrue(p.ready)
            self.assertFalse(p.captions['a'].intersects(hud.box))
            positions.append(p.captions['a'].top())
        self.assertEqual(len(set(positions[1:])),1)
        self.assertLess(positions[1],positions[0])
        print('50 alternating HUD frames, moves',sum(a!=b for a,b in zip(positions,positions[1:])))

    def test_real_snapshots(self):
        from twobyteasr.projects.studio_project import (
            StudioMedia, SubtitleProject, StudioCue, SubtitleStyle, StudioSpeaker)
        from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
        from copy import deepcopy
        project = SubtitleProject(media=StudioMedia('missing.mp4', duration_ms=6000),
            speakers=[StudioSpeaker('A'),StudioSpeaker('B')],
            styles=[SubtitleStyle('default','Default', font_size=100,outline_width=15)],
            cues=[StudioCue(key,0,3000,'多人同步顯示',speaker_id=key) for key in 'AB'])
        snapshots = [build_visual_cue_snapshot(project, c.id) for c in project.cues]
        original = deepcopy(project.to_dict())
        blocks = from_snapshots(snapshots)
        for ratio in SIZES:
            plan = solve((1920,1080),ratio,'fit',[],blocks)
            self.assertTrue(plan.ready,plan.errors)
            self.assertFalse(plan.layers['A'].intersects(plan.layers['B']))
        self.assertEqual(original,project.to_dict())

    def test_grid(self):
        count = 0
        for ratio in SIZES:
            for mode in ('fit','follow','split'):
                for x in (0,150,735,1600):
                    regions = [Region('face',QRectF(x,250,145,150)),
                               Region('vtuber',QRectF(1660,620,260,400)),
                               Region('hud',QRectF(0,0,500,90)),
                               Region('burned',QRectF(300,910,1150,140))]
                    p = solve((1920,1080),ratio,mode,regions,
                              [Block('a',1500,130),Block('b',780,85)])
                    self.assertTrue(p.ready,(ratio, mode,x,p.errors))
                    self.assertTrue(all(p.views[0].source.contains(r.box) for r in regions))
                    for view in p.views:
                        for r in regions:
                            if view.source.intersects(r.box):
                                self.assertTrue(view.source.contains(r.box))
                    self.assertFalse(p.captions['a'].intersects(p.captions['b']))
                    for rect in p.captions.values():
                        self.assertTrue(p.safe.contains(rect))
                        self.assertFalse(any(rect.intersects(r.box) for r in p.obstacles))
                        count += 1
        print('grid 48 scenes, 0 overlaps /',count,'caption boxes')

    def test_widget(self):
        from PySide6.QtCore import Qt, QPoint
        from PySide6.QtGui import QImage, QColor, QPainter, QFont, QFontDatabase
        from PySide6.QtTest import QTest
        from twobyteasr.studio.portrait_canvas import PortraitCanvas, viewport
        import numpy as np
        font_path = Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/msjh.ttc'
        family = 'Microsoft JhengHei'
        if font_path.is_file():
            font_id = QFontDatabase.addApplicationFont(str(font_path))
            family = QFontDatabase.applicationFontFamilies(font_id)[0]
        def image(w,h,color,label):
            img = QImage(w,h,QImage.Format_RGB32)
            img.fill(QColor(color))
            painter = QPainter(img)
            font = QFont(family)
            font.setPixelSize(int(h*.55))
            painter.setFont(font)
            painter.setPen(QColor('white'))
            painter.drawText(img.rect(),Qt.AlignCenter,label)
            painter.end()
            return img
        frame = image(1920,1080,'#203a52','')
        face = Region('host',QRectF(1200,180,420,420))
        painter = QPainter(frame)
        painter.setBrush(QColor('#e7aa70'))
        painter.drawEllipse(face.box)
        painter.end()
        ink = {'a':image(1300,130,'#ff0080','兩端完整 · 字幕測試 · ABC')}
        w = PortraitCanvas()
        w.setFont(QFont(family,11))
        w.resize(740,1080)
        w.ensurePolished()
        w.layout().activate()
        w.picture.setFixedSize(630,960)
        w.set_frame(frame,[face],[Block('a',1300,130)],ink)
        before = w.plan.parameters()
        w.vertical.click()
        self.assertEqual(w.plan.size,(1080,1920))
        self.assertTrue(w.confirm.isEnabled(),w.status.text())
        params = []
        w.accepted.connect(params.append)
        w.confirm.click()
        self.assertEqual(params[0]['size'],[1080,1920])
        if os.environ.get('PORTRAIT_EVIDENCE'):
            import json
            (Path(os.environ['PORTRAIT_EVIDENCE'])/'parameters.json').write_text(
                json.dumps(params[0],indent=2), encoding='utf8')
        def capture(name):
            pic = w.picture.grab().toImage().convertToFormat(QImage.Format_RGBA8888)
            if os.environ.get('PORTRAIT_EVIDENCE'):
                self.assertTrue(pic.save(str(Path(os.environ['PORTRAIT_EVIDENCE'])/(name+'.png'))))
            return np.frombuffer(pic.constBits(),dtype=np.uint8).reshape(pic.height(),pic.width(),4).copy()
        capture('guides')
        if os.environ.get('PORTRAIT_EVIDENCE'):
            self.assertTrue(w.grab().save(str(Path(os.environ['PORTRAIT_EVIDENCE'])/'panel.png')))
        w.guides.click()
        pixels = capture('vertical')
        rows,cols = np.where((pixels[:,:,0]>245)&(pixels[:,:,1]<15)&(pixels[:,:,2]>110))
        expected = viewport(w.plan,QRectF(w.picture.rect())).map(QRectF(*params[0]['layers']['a']))
        error = max(abs(a-b) for a,b in zip((cols.min(),rows.min(),cols.max()+1,rows.max()+1),
                                           expected.getCoords()))
        print('preview to parameters, maximum edge error in preview px',error)
        self.assertLessEqual(error,1)
        start = expected.center().toPoint()
        QTest.mousePress(w.picture,Qt.LeftButton,pos=start)
        QTest.mouseRelease(w.picture,Qt.LeftButton,pos=start-QPoint(0,50))
        self.assertIn('a',w.locks)
        self.assertTrue(w.plan.ready,w.status.text())
        w.undo.click()
        self.assertEqual(w.plan.parameters(),params[0])
        w.lock('a',(.5,.01))
        self.assertFalse(w.confirm.isEnabled())
        self.assertIn('鎖定',w.status.text())
        w.undo.click()
        w.configure('9:16','split')
        self.assertTrue(w.plan.ready)
        capture('split')
        w.undo.click()
        w.undo.click()
        self.assertEqual(before,w.plan.parameters())
        for ratio in SIZES:
            w.configure(ratio,'follow')
            output = w.plan.parameters()
            pixels = capture('ratio-'+ratio.replace(':','x'))
            rows, cols = np.where((pixels[:,:,0]>245)&(pixels[:,:,1]<15)&(pixels[:,:,2]>110))
            # Independently undo the centered viewport fit using just the emitted JSON.
            width, height = output['size']
            s = min(pixels.shape[1]/width,pixels.shape[0]/height)
            x0, y0 = (pixels.shape[1]-width*s)/2, (pixels.shape[0]-height*s)/2
            x,y,bw,bh = output['layers']['a']
            err = max(abs(a-b) for a,b in zip((cols.min(),rows.min(),cols.max()+1,rows.max()+1),
                       (x0+x*s,y0+y*s,x0+(x+bw)*s,y0+(y+bh)*s)))
            self.assertLessEqual(err,1)
            # Check the actual source crop independently using the marker's center.
            ys,xs = np.where((pixels[:,:,0]==231)&(pixels[:,:,1]==170)&(pixels[:,:,2]==112))
            view = output['views'][0]
            left,top,sw,sh = view['source']
            tx,ty,tw,th = view['target']
            cx = x0+s*(tx+(face.box.center().x()-left)*tw/sw)
            cy = y0+s*(ty+(face.box.center().y()-top)*th/sh)
            center_error = max(abs(xs.mean()+.5-cx),abs(ys.mean()+.5-cy))
            self.assertLessEqual(center_error,1)
            print(ratio, 'edge / marker error px',round(err,3),round(center_error,3))
        w.set_frame(frame,[],[Block('a',400,120)],{})
        self.assertIsNone(w.plan)
        self.assertFalse(w.confirm.isEnabled())
        print('click portrait -> emit -> drag -> undo -> conflicting lock blocked -> undo -> split -> undo twice OK')

if __name__ == '__main__':
    unittest.main(verbosity=2)
