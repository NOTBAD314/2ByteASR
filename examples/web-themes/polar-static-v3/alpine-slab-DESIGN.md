# 雪脊切面 — 静态设计计划（未生成英雄帧）

状态：BLOCKED_MOTIF_ASSET。该文档不是可提交的静态候选，未进行图像验收或真人选择。

## silhouette

长条斜切冰雪板在中部断成两块互扣切面，右端熊侧身扶住上扬的板缘，整体向右昂起

## hierarchy

文字第一，熊与局部冰雪框第二，刻痕等材质第三

## font

Smiley Sans为表现字体；本地字体注入，不用系统默认替代

## material

原生斜体得意黑、低饱和蓝灰压纹、硬质雪层与细刻线；比承台更紧凑的运动器材结构

## palette_roles

{
  "ice_white": "#F4FCFF",
  "ice_blue": "#C7E8F4",
  "blue_grey": "#7699AE",
  "deep_blue": "#213949",
  "glacier": "#69BCD9"
}

## semantic_integration

右侧熊的前掌与上扬雪板接触，雪板切面沿正文基线推进，熊的侧脸回看文字而非浮在角落

## motion_beats

{
  "build": "两段雪板从同一切口咬合成字幕载体",
  "breathe": "短暂镜片反射沿板面方向扫过一次",
  "resolve": "雪板退回切口，熊顺势侧身收掌"
}

## safe_area

{
  "canvas": [
    1920,
    1080
  ],
  "bounds": [
    96,
    810,
    1824,
    1026
  ]
}

## asset_source

{
  "kind": "pending",
  "description": "内置image_gen返回HTTP 404，未获得合格透明北极熊滑雪镜PNG/WebP；禁止SVG/emoji/白块代替"
}
