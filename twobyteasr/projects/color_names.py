"""Named colors accepted by Qt 6.9. Checked against QColor by the project tests."""
import re

_NAMES = frozenset((
    'aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet '
    'brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan '
    'darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta '
    'darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue '
    'darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey '
    'dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray '
    'green greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender lavenderblush '
    'lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen '
    'lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey '
    'lightsteelblue lightyellow lime limegreen linen magenta maroon mediumaquamarine mediumblue '
    'mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise '
    'mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive '
    'olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred '
    'papayawhip peachpuff peru pink plum powderblue purple red rosybrown royalblue saddlebrown '
    'salmon sandybrown seagreen seashell sienna silver skyblue slateblue slategray slategrey snow '
    'springgreen steelblue tan teal thistle tomato transparent turquoise violet wheat white '
    'whitesmoke yellow yellowgreen '
).split())
_HEX = re.compile(r'#[0-9a-fA-F]+\Z')


def valid_color(name):
    if name.startswith('#') and name.isascii() and chr(0) not in name:
        return len(name)-1 in (3,6,8,9,12) and bool(_HEX.fullmatch(name))
    if name.isascii() and chr(0) not in name and len(name)<256:
        return name.lower().replace(' ','').replace('\t','') in _NAMES
    # Preserve Qt's behaviour for legacy unusual strings (Unicode, NUL or oversized input).
    from PySide6.QtGui import QColor
    return QColor.isValidColorName(name)
