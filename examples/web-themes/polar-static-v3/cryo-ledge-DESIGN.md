# 冰原承台 — 静态设计计划（未生成英雄帧）

状态：BLOCKED_MOTIF_ASSET。该文档不是可提交的静态候选，未进行图像验收或真人选择。

## silhouette

左侧厚实熊肩与前掌接入横向冰岩承台，正文从熊的右侧起读，整簇呈低矮阶梯轮廓

## hierarchy

文字第一，熊与局部冰雪框第二，刻痕等材质第三

## font

ZCOOL QingKe HuangYou为表现字体；本地字体注入，不用系统默认替代

## material

窄而厚的黄油体、冷色层叠切边、深蓝灰冰岩和细密霜点；中等信息密度

## palette_roles

{
  "ice_white": "#F4FCFF",
  "ice_blue": "#C7E8F4",
  "blue_grey": "#7699AE",
  "deep_blue": "#213949",
  "glacier": "#69BCD9"
}

## semantic_integration

北极熊双掌压住冰台左侧的受力面，框边从掌下延伸托住整行文字，熊的视线引导起读

## motion_beats

{
  "build": "冰台沿受力方向层层压实，文字稳定落在承台内",
  "breathe": "镜片完成一次轻微折光后静止",
  "resolve": "熊抬掌，冰台从左向右收拢带走文字"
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
