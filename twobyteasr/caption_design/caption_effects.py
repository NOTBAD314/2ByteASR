"""Executable material/motion examples for the existing source authoring path.

No renderer or timeline lives here. The exact same HTML and MotionSpec contract
is validated, serialized and consumed by the shared production renderer.
"""


def capability_text():
    return '''可复用做法（什么题材都能用，挑合适的，也可以自己写）：
一、带质感又清楚的字：同一个定位组里放几层同样的字。后一层 aria-hidden，用实色承担厚度和阴影；前一层是唯一的 data-semantic-text="true" 正文，透明填字露出质感，并写 text-shadow:none，影子就不会透进笔画。例：<div class="material-group"><div class="type-depth" aria-hidden="true">{{text}}</div><div class="type-face" data-semantic-text="true">{{text}}</div><div class="front-shell" aria-hidden="true"></div></div>。各层共用 font-family:var(--wt-font)、font-size:var(--wt-size)、行高、字距和内边距；depth 绝对定位 inset:0，face 相对定位。.type-face [data-caption-text] 写 background-clip:text;-webkit-background-clip:text;-webkit-text-fill-color:transparent，背景叠几层不均匀的 radial-gradient、细纹和主色。整句共用一块背景，纹理才连得起来。SVG 纹理与遮罩放内部 defs，用 url(#id) 引用。前壳 inset:0，只稀疏盖住边角，字就像嵌在里面。
二、轻颤：给最内层单独一个容器写 wiggle 轨，落位和进退场各用外面的容器，三种动作就不会打架。整句例：{"selector":".material-wiggle","phase":"breathe","start":0,"end":1,"ease":"none","from":{"x":0,"y":0,"rotation":0},"to":{"x":0,"y":0,"rotation":0},"wiggle":{"amplitudeX":1.0,"amplitudeY":0.65,"rotation":0.1,"frequency":1.6,"seed":29,"intensity":1,"fadeInMs":160,"fadeOutMs":180}}。想要一下短震，就在更内层再写一条，加 durationMs:180、minCueMs:2600，frequency 取 22；短句会自动略过它。
三、碎开与拼合：把框、字、前壳放进同一个片组，每片用静态 polygon 裁出，合起来盖住整个主体，坐标一致，纹理就对得上。入场各片短距离归位，退场沿各自的裂缝转开、落下，字跟着所在的那片一起走。轨道最多 64 条。'''
