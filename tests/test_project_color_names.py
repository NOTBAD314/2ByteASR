from PySide6.QtGui import QColor
from twobyteasr.projects.color_names import valid_color


def test_all_named_colors_and_hex_shapes_agree_with_qt():
    cases = list(QColor.colorNames()) + ['red\0X','\xa0blue','not a colour','yellow\n','']
    for name in QColor.colorNames():
        cases.extend((name.upper(),name[:2]+' \t'+name[2:]))
    for n in range(18):
        cases.extend(('#'+'a'*n,'#'+'7'*n,'#'+'0'*n+'x'))
    for text in cases:
        assert valid_color(text)==QColor.isValidColorName(text),repr(text)
