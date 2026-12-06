"""One pixel-coordinate renderer for the editor and full-resolution exports."""
from __future__ import annotations

from collections import OrderedDict
from functools import lru_cache
import json
import math
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QRectF, Qt, QSaveFile
from PySide6.QtGui import (QColor, QFont, QImage, QImageReader, QImageWriter, QPainter,
                          QPen, QTextBlockFormat, QTextCharFormat, QTextCursor,
                          QTextDocument, QTextOption)

from .cover_document import MAX_PIXELS, MAX_ASSET_BYTES, valid_size
from .cover_blend_styles import blend_mode, effect_padding, number, style_glyphs


def read_image_bytes(data):
    if len(data) > MAX_ASSET_BYTES:
        raise ValueError('图片文件超过 256 MB。')
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    buffer.open(QIODevice.ReadOnly)
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.width()*size.height() > MAX_PIXELS:
        raise ValueError('图片超过 6400 万像素，请先缩小原文件。')
    image = reader.read()
    if image.isNull():
        raise ValueError('无法读取图片：'+reader.errorString())
    if image.text('cover-effect-pad'):
        image.setText('cover-effect-pad','')
    image.setDevicePixelRatio(1)
    return image.convertToFormat(QImage.Format_ARGB32_Premultiplied)


def load_image_file(filename):
    path = Path(filename)
    if path.stat().st_size > MAX_ASSET_BYTES:
        raise ValueError('图片文件超过 256 MB。')
    data = path.read_bytes()
    return data, read_image_bytes(data)


def image_filter():
    supported = sorted({bytes(fmt).decode('ascii') for fmt in QImageReader.supportedImageFormats()})
    return '图片 ('+' '.join('*.'+fmt for fmt in supported)+')'


@lru_cache(maxsize=512)
def _load_font_file(filename):
    # Register only the selected face in this application, including fonts
    # discovered in local directories but not registered system-wide.
    from PySide6.QtGui import QFontDatabase
    return QFontDatabase.addApplicationFont(filename)


def text_font(style):
    from ..caption_style.font_metadata import resolve_local_face
    face, warning = resolve_local_face(str(style.get('family', 'Source Han Sans SC')),
                                      int(style.get('weight', 900)), str(style.get('font_style', '')))
    _load_font_file(face.file)
    font = QFont(face.family)
    font.setStyleName(face.style)
    font.setWeight(QFont.Weight(face.weight))
    font.setPixelSize(max(8, min(2048, round(float(style.get('size', 96))))))
    font.setHintingPreference(QFont.PreferNoHinting)
    return font, warning, face


def render_text(layer):
    style = layer.style
    font, warning, _ = text_font(style)
    stroke = max(0, min(100, float(style.get('stroke', 0))))
    blur = max(0, min(100, float(style.get('shadow_blur', 0)))) if style.get('shadow') else 0
    dx = float(style.get('shadow_x', 0)) if style.get('shadow') else 0
    dy = float(style.get('shadow_y', 0)) if style.get('shadow') else 0
    padding = math.ceil(stroke + blur*3 + max(abs(dx), abs(dy)) + 4)
    effects = style.get('effects')
    if effects:
        stroke = 0
        padding = effect_padding(effects) + math.ceil(abs(math.tan(math.radians(
            number(effects.get('skew'), low=-35, high=35)))) * font.pixelSize()/2)
    width = max(padding*2+16, math.ceil(style.get('layout_width', layer.width)))
    document = QTextDocument()
    document.setDocumentMargin(0)
    document.setDefaultFont(font)
    option = QTextOption()
    option.setUseDesignMetrics(True)
    option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
    document.setDefaultTextOption(option)
    document.setPlainText(layer.text)
    document.setTextWidth(width-padding*2)
    cursor = QTextCursor(document)
    cursor.select(QTextCursor.Document)
    char_format = QTextCharFormat()
    char_format.setFont(font)
    char_format.setForeground(QColor('#ffffff' if effects else style.get('color', '#ffffff')))
    if stroke:
        pen = QPen(QColor(style.get('stroke_color', '#152c28')), stroke*2)
        pen.setJoinStyle(Qt.RoundJoin)
        char_format.setTextOutline(pen)
    cursor.setCharFormat(char_format)
    block_format = QTextBlockFormat()
    block_format.setAlignment({'left': Qt.AlignLeft, 'center': Qt.AlignHCenter, 'right': Qt.AlignRight}.get(style.get('alignment'), Qt.AlignLeft))
    cursor.setBlockFormat(block_format)
    height = math.ceil(document.size().height()) + padding*2
    if width*height > MAX_PIXELS:
        raise ValueError('文字图层过大，请减小字号或缩短内容。')
    ink = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    ink.fill(Qt.transparent)
    painter = QPainter(ink)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    painter.translate(padding, padding)
    if stroke:
        # Warm Qt's glyph cache before its first outlined draw on a cold font engine.
        warm = QImage(1, 1, QImage.Format_ARGB32_Premultiplied)
        warm.fill(Qt.transparent)
        with QPainter(warm) as primer:
            primer.setRenderHints(painter.renderHints())
            primer.setFont(font)
            primer.drawText(0, 0, layer.text)
    document.drawContents(painter)
    if stroke:
        # QTextDocument paints an outline centered over the glyph edge. Restore
        # the full fill above it, so a large outline cannot eat a Heavy face.
        char_format.setTextOutline(QPen(Qt.NoPen))
        cursor.setCharFormat(char_format)
        document.drawContents(painter)
    painter.end()
    if effects:
        return style_glyphs(ink, style), warning
    if not style.get('shadow'):
        return ink, warning
    # Straight RGBA conversion before blur avoids dark fringes on transparent
    # PNGs. The same raster is painted on the canvas and the export snapshot.
    from PIL import Image, ImageFilter
    rgba = ink.convertToFormat(QImage.Format_RGBA8888)
    alpha = Image.frombytes('RGBA', (width, height), bytes(rgba.constBits())).getchannel('A')
    if blur:
        alpha = alpha.filter(ImageFilter.GaussianBlur(blur))
    color = QColor(style.get('shadow_color', '#b0000000'))
    alpha = alpha.point(lambda value: round(value*color.alphaF()))
    shadow = Image.new('RGBA', (width, height), (color.red(), color.green(), color.blue(), 0))
    shadow.putalpha(alpha)
    shadow_image = QImage(shadow.tobytes(), width, height, width*4, QImage.Format_RGBA8888).copy()
    result = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    result.fill(Qt.transparent)
    painter = QPainter(result)
    painter.drawImage(int(dx), int(dy), shadow_image)
    painter.drawImage(0, 0, ink)
    painter.end()
    return result, warning


class CoverRenderer:
    def __init__(self, *, preview=False):
        self.images = {}
        self.grades = OrderedDict()
        self.pixel_scales = {}
        self.texts = OrderedDict()
        self.warnings = {}
        self.preview = preview

    def release_unused(self, document):
        used = {layer.asset for layer in document.layers}
        self.images = {key: value for key, value in self.images.items() if key in used}
        self.grades = OrderedDict((key,value) for key,value in self.grades.items() if key[0] in used)

    def layer_image(self, document, layer):
        if layer.kind == 'image':
            if layer.asset not in self.images:
                if layer.asset not in document.assets:
                    raise ValueError('素材缺失，请选择该图层并重新定位素材。')
                self.remember_image(layer.asset, read_image_bytes(document.assets[layer.asset]))
            source = self.images[layer.asset]
            filters, strokes = layer.style.get('filters', {}), layer.style.get('retouch', [])
            effects = layer.style.get('effects')
            if not filters and not strokes and not effects:
                return source
            key = layer.asset, json.dumps([filters,strokes,effects],sort_keys=True)
            if key not in self.grades:
                from .cover_filters import apply_filters
                scale = self.pixel_scales.get(layer.asset,1)
                image = apply_filters(source,filters,strokes,pixel_scale=scale)
                if effects:
                    from .cover_blend_styles import style_photo
                    image = style_photo(image,effects,scale)
                self.grades[key] = image
                while len(self.grades)>1 and (len(self.grades)>8 or sum(i.sizeInBytes() for i in self.grades.values())>96*1024*1024):
                    self.grades.popitem(last=False)
            self.grades.move_to_end(key)
            return self.grades[key]
        key = json.dumps([layer.text, layer.width, layer.style], ensure_ascii=False, sort_keys=True)
        if key not in self.texts:
            self.texts[key], self.warnings[layer.id] = render_text(layer)
            while len(self.texts) > 24 or (len(self.texts) > 1 and sum(i.sizeInBytes() for i in self.texts.values()) > 96*1024*1024):
                self.texts.popitem(last=False)
        self.texts.move_to_end(key)
        return self.texts[key]

    def remember_image(self, asset, image):
        self.images[asset] = image

    def prepare(self, document):
        for layer in document.layers:
            try:
                self.layer_image(document, layer)
            except (ValueError, OSError):
                # The canvas displays invalid assets in their original slots.
                pass
        return self

    def adopt(self, renderer):
        self.images.update(renderer.images)
        self.texts.update(renderer.texts)
        self.warnings.update(renderer.warnings)
        while len(self.texts) > 24 or (len(self.texts) > 1 and sum(i.sizeInBytes() for i in self.texts.values()) > 96*1024*1024):
            self.texts.popitem(last=False)

    def layer_rect(self, document, layer):
        if layer.kind == 'image' or 'layout_width' in layer.style:
            return QRectF(0, 0, layer.width, layer.height)
        image = self.layer_image(document, layer)
        return QRectF(0, 0, image.width(), image.height())

    @staticmethod
    def image_target(target,image):
        pad = int(image.text('cover-effect-pad') or 0) if image is not None else 0
        if not pad:
            return target
        dx = pad*target.width()/max(1,image.width()-2*pad)
        dy = pad*target.height()/max(1,image.height()-2*pad)
        return target.adjusted(-dx,-dy,dx,dy)

    @staticmethod
    def paint_layer(painter, layer, target, image):
        painter.save()
        painter.setCompositionMode(blend_mode(layer.style))
        if layer.style.get('rotation'):
            painter.translate(target.center())
            painter.rotate(layer.style['rotation'])
            painter.translate(-target.center())
        painter.setOpacity(layer.opacity)
        painter.drawImage(CoverRenderer.image_target(target,image), image, QRectF(image.rect()))
        painter.restore()

    def render(self, document, *, jpeg=False, max_side=None):
        width, height = valid_size(document.width, document.height)
        scale = min(1., max_side / max(width, height)) if max_side else 1.
        out_width, out_height = max(1, round(width * scale)), max(1, round(height * scale))
        result = QImage(out_width, out_height, QImage.Format_ARGB32_Premultiplied)
        if result.isNull():
            raise MemoryError('无法分配画布内存，请减小画布尺寸。')
        flatten = jpeg and any(layer.visible and layer.style.get('blend_mode','normal')!='normal'
                               for layer in document.layers)
        result.fill(QColor(document.jpeg_background if jpeg and not flatten else document.background))
        painter = QPainter(result)
        painter.scale(out_width / width, out_height / height)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        try:
            painter.setClipRect(QRectF(0, 0, width, height))
            for layer in document.layers:
                if not layer.visible:
                    continue
                image = self.layer_image(document, layer)
                target = self.layer_rect(document, layer).translated(layer.x, layer.y)
                self.paint_layer(painter, layer, target, image)
        finally:
            painter.end()
        if flatten:
            flat = QImage(result.size(),QImage.Format_RGB32)
            flat.fill(QColor(document.jpeg_background))
            painter = QPainter(flat)
            painter.drawImage(0,0,result)
            painter.end()
            return flat
        return result


def export_image(document, filename, *, quality=95):
    destination = Path(filename)
    suffix = destination.suffix.lower()
    if suffix not in ('.png', '.jpg', '.jpeg'):
        raise ValueError('请选择 PNG 或 JPEG 文件。')
    started = perf_counter()
    image = CoverRenderer().render(document, jpeg=suffix != '.png')
    rendered = perf_counter()
    handle = QSaveFile(str(destination))
    handle.setDirectWriteFallback(False)
    if not handle.open(QIODevice.WriteOnly):
        raise OSError('无法创建输出文件：'+handle.errorString())
    writer = QImageWriter(handle, b'png' if suffix == '.png' else b'jpeg')
    writer.setQuality(max(1, min(100, int(quality))))
    if not writer.write(image):
        handle.cancelWriting()
        raise OSError('图片写入失败：'+writer.errorString())
    encoded = perf_counter()
    if not handle.commit():
        raise OSError('无法完成保存，原文件保持不变：'+handle.errorString())
    return dict(path=str(destination), width=image.width(), height=image.height(), format=suffix[1:],
                stages_ms={'composite': (rendered - started) * 1000,
                           'encode_and_write': (encoded - rendered) * 1000,
                           'atomic_commit': (perf_counter() - encoded) * 1000})
