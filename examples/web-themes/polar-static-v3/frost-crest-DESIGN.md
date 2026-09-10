# 霜雪徽冠 — 静态设计计划（未生成英雄帧）

状态：BLOCKED_MOTIF_ASSET。该文档不是可提交的静态候选，未进行图像验收或真人选择。

## silhouette

中央北极熊双掌伏在宽阔霜雪盾形框上缘，正文在其下完整横排，左右冰肩构成对称徽冠

## hierarchy

文字第一，熊与局部冰雪框第二，刻痕等材质第三

## font

ZCOOL KuaiLe为表现字体；本地字体注入，不用系统默认替代

## material

快乐体的圆润字面、冰瓷渐变、细霜粒与柔和层边；低密度但框体完整，整体更有收藏徽章感

## palette_roles

{
  "ice_white": "#F4FCFF",
  "ice_blue": "#C7E8F4",
  "blue_grey": "#7699AE",
  "deep_blue": "#213949",
  "glacier": "#69BCD9"
}

## semantic_integration

熊双掌扣住中央徽冠上缘，耳朵与框体冰肩共同形成一体轮廓；镜片和鼻吻占明确可辨面积

## motion_beats

{
  "build": "徽冠冰肩向外展开，熊顺着框体升起，正文在下方显现",
  "breathe": "正文静读，仅镜片留一次短促反光",
  "resolve": "熊与徽冠整体合拢，保持完整轮廓退出"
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
