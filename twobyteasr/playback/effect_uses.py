"""What each effect, transition and look is good for, and what this app does not have (2026-12-23).

Read by the AI's ``list_effects``: 「回忆」, 「打中」 or "flashback" must lead somewhere although no name says so. The
members of a use stand in the order an editor of a game recording would try them, chosen from rendered pictures of all
of them; that order is the ranking. A test asks for a use for everything in the catalogues, so a new effect needs one.
繁體 and pinyin need no entry of their own: the search folds them.
"""
from __future__ import annotations

from functools import lru_cache

# use: (other words for it, its members, best first)
USES: dict[str, tuple[str, str]] = {
    # ---- moments
    '冲击': ('打中、击中、命中、受击、受伤、掉血、打飞、击飞、挨打、重击、重拳、暴击、爆击、击杀、爆头、开枪、中弹、爆炸、撞击、碰撞、砸下来、'
             '放大招、开大、震屏、抖屏、晃动、高能、震撼、有力、'
             'hit、impact、punch、explosion、explode、crash、kill、critical、headshot、powerful',
             'effect:impact_shake effect:impact_pop transition:impact_flash effect:zoom_blur_fx transition:shake_transition effect:rgb_split '
             'transition:impact_zoom look:epic effect:rgb_jitter transition:elastic_zoom_cut'),
    '惊讶': ('震惊、惊吓、惊喜、惊人、吃惊、吓一跳、吓到、意外、想不到、没想到、剧情反转、转折、恍然大悟、离谱、'
             'surprise、surprising、shock、shocking、wow、plot twist、jump scare',
             'effect:impact_pop transition:impact_flash effect:zoom_blur_fx effect:invert transition:impact_zoom effect:bulge transition:pop_motion'),
    '搞笑': ('好笑、笑点、笑死、笑出声、大笑、爆笑、翻车、滑稽、逗、整活、沙雕、恶搞、鬼畜、可爱、调皮、吐槽、funny、comedy、comic relief、meme、joke、laugh、cute、silly',
             'effect:elastic_bounce effect:bulge effect:fish_eye transition:spring_motion effect:pendulum effect:pinch transition:star_wipe '
             'effect:furikake transition:pop_motion'),
    '尴尬': ('冷场、尬住、沉默、无语、无奈、冷笑话、社死、awkward、cringe、silence、speechless',
             'effect:slow_zoom effect:mono effect:vignette look:mono-punch transition:radial_wipe'),
    '紧张': ('悬疑、恐怖、惊悚、危险、危机、残血、丝血、神秘、心跳、心跳加速、不安、压迫感、压抑、阴森、诡异、可怕、害怕、'
             'tension、tense、suspense、horror、scary、thriller、danger、dangerous、creepy、nervous、dramatic、heartbeat',
             'effect:vignette look:thriller effect:slow_zoom transition:dip_black effect:film_jitter effect:cool look:noir effect:bleach '
             'transition:flicker effect:rolling_shutter look:cold-blue'),
    '愤怒': ('生气、发火、暴怒、暴躁、暴走、红温、angry、anger、rage、furious、mad',
             'effect:impact_shake effect:solid_color effect:rgb_jitter effect:zoom_blur_fx effect:contrast'),
    '热血': ('燃、战斗、战场、团战、决战、对决、连杀、五杀、史诗、霸气、帅气、精彩、名场面、高光时刻、epic、battle、fight、boss fight、badass、hype',
             'look:epic effect:zoom_blur_fx transition:impact_whip effect:contrast look:blockbuster transition:motion_camera effect:rays_fx '
             'transition:iris_punch effect:saturation'),
    '回忆': ('回想、想起、闪回、往事、怀念、从前、小时候、童年、flashback、memory、memories、remember、nostalgia、the past',
             'effect:sepia transition:blur_dissolve look:faded-vintage effect:mono transition:film_dissolve effect:fade_film look:home-movie '
             'effect:old_film look:seventies transition:impact_flash look:dreamy look:selenium'),
    '梦幻': ('梦境、做梦、浪漫、唯美、温柔、朦胧、仙气、童话、心动、恋爱、dream、dreamy、romantic、fairy、fairytale、love',
             'effect:bloom look:dreamy transition:glow_transition look:sakura effect:light_leak_fx transition:blur_dissolve look:airy '
             'effect:glow_pro transition:chroma_leaks look:golden-hour transition:add_dissolve'),
    '庆祝': ('胜利、赢了、通关、成功、出金、出货、金色传说、欧气、抽中、中奖、欧皇、开心、高兴、喜悦、撒花、彩纸、'
             'confetti、celebrate、celebration、victory、win、winner、party、happy、jackpot、lucky',
             'effect:furikake effect:rays_fx transition:star_wipe effect:particular effect:glow_pro look:golden-hour effect:physics_3d '
             'transition:flare transition:rays'),
    '失落': ('失败、输了、死亡、死了、阵亡、团灭、歪了、悲伤、难过、伤心、沮丧、崩溃、绝望、破防、遗憾、孤独、后悔、'
             'sad、sadness、fail、failure、lose、defeat、death、dead、dies、lonely、despair、game over、regret',
             'effect:mono look:mono-punch effect:cool transition:dip_black effect:vignette look:cold-blue effect:bleach look:silver '
             'effect:fade_film transition:tv_power'),
    '眩晕': ('头晕、晕了、醉酒、喝醉、中毒、迷糊、迷幻、幻觉、昏迷、催眠、dizzy、drunk、poison、trippy、psychedelic、hallucination、hypnosis',
             'effect:wave_warp effect:radial_blur_fx effect:echo_trail transition:radial_blur effect:turbulent_displace effect:pendulum '
             'look:acid effect:mirror_tiles transition:liquid transition:kaleido_transition effect:hue_rotate effect:solarize '
             'transition:solar_transition'),
    # ---- jobs
    '速度': ('速度感、快速、冲刺、疾跑、飞驰、追逐、追赶、赶路、speed、fast、rush、dash、chase、motion',
             'effect:zoom_blur_fx effect:directional_blur_fx transition:impact_whip effect:echo_trail transition:rgb_whip '
             'transition:stretch_slide transition:directional_blur transition:zoom_smear transition:motion_camera transition:travel_motion '
             'transition:impact_zoom effect:rolling_shutter'),
    '聚焦': ('强调、重点、突出、主体、引导视线、聚光灯、focus、highlight、emphasis、emphasize、attention、subject、spotlight',
             'effect:vignette effect:solid_color look:spotlight-face effect:slow_zoom look:stage effect:tilt_shift effect:edge_glow '
             'transition:iris_punch transition:lens_blur'),
    '遮挡': ('遮住、遮脸、挡住、挡脸、盖住、隐藏、隐私、censor、censored、hide、cover up、privacy',
             'effect:mosaic effect:gaussian_blur effect:box_blur effect:solid_color effect:zoom_mosaic transition:pixel_transition'),
    '虚化': ('模糊、失焦、柔焦、对焦、景深、虚化外圈、blur、blurry、blurred、defocus、out of focus、depth of field',
             'effect:gaussian_blur effect:tilt_shift effect:box_blur transition:lens_blur transition:blur_dissolve effect:portrait_blur '
             'effect:zoom_blur_fx effect:directional_blur_fx effect:radial_blur_fx'),
    '换场': ('转场、过渡、切换、场景切换、换地点、换地方、下一段、transition、scene change、location、meanwhile',
             'transition:impact_whip transition:impact_push transition:dip_black transition:impact_flash transition:blur_dissolve '
             'transition:impact_dissolve transition:linear_wipe transition:clock_wipe transition:page_peel transition:impact_zoom '
             'transition:film_roll transition:dip_color transition:tween_transition transition:pull_motion transition:split_slide '
             'transition:mirror_wipe transition:radial_wipe transition:frame_wipe transition:soft_wipe transition:panel_wipe '
             'transition:louver transition:blinds_switch transition:slice_wipe transition:block_motion transition:stretch_wipe '
             'transition:plateau_wipe transition:wave_wipe transition:shape_flow transition:shape_dissolve transition:stripe '
             'transition:turbulent_dissolve transition:luma_fade'),
    '时间流逝': ('换时间、第二天、几天后、一段时间后、章节、下一章、time passes、next day、later、chapter',
             'transition:dip_black transition:clock_wipe transition:film_dissolve transition:page_peel transition:film_roll transition:light_sweep'),
    '柔和': ('平缓、自然一点、不明显、低调、温和、温馨、治愈、soft、gentle、smooth、subtle',
             'transition:blur_dissolve transition:impact_dissolve look:soft-portrait transition:film_dissolve effect:bloom look:negative '
             'transition:soft_wipe transition:luma_fade transition:lens_blur transition:turbulent_dissolve'),
    '节奏': ('卡点、踩点、鼓点、动感、律动、爆闪、闪烁、跟着音乐、混剪、蒙太奇、beat、rhythm、on the beat、montage、mv',
             'effect:impact_pop transition:elastic_zoom_cut transition:impact_flash effect:impact_shake transition:flicker effect:rgb_jitter '
             'transition:pop_motion effect:zoom_mosaic look:synthwave transition:block_motion transition:split_slide transition:slice_wipe '
             'transition:blinds_switch'),
    '立体': ('翻转、转圈、三维、空间感、rotate、flip、three dimensional',
             'transition:spin_3d transition:flip_motion transition:impact_spin transition:spinback_3d transition:roll_3d transition:roll_slide '
             'transition:fold_motion'),
    '校正': ('太暗、看不清、太亮、过曝、欠曝、偏色、偏黄、白平衡、发灰、灰蒙蒙、提亮、变亮、调亮、'
             'fix、correct、correction、brighten、brighter、too dark、too bright、overexposed、underexposed、white balance、washed out',
             'look:low-light effect:shadows effect:exposure look:clean-pop effect:highlights look:warm-indoor effect:contrast '
             'look:log-to-video effect:sharpen effect:lens_distortion'),
    '调色': ('滤镜、色调、配色、颜色、鲜艳、color grading、color grade、filter、vivid、colorful、lut',
             'look:clean-pop effect:saturation look:teal-orange effect:contrast look:slide effect:teal_orange effect:warm effect:cool '
             'look:film-warm look:cold-blue effect:hue_rotate look:cross-process effect:cross_process'),
    '人像': ('美颜、磨皮、皮肤、自拍、真人、portrait、beauty、skin、selfie',
             'look:soft-portrait look:beauty look:spotlight-face look:golden-hour look:negative'),
    '背景': ('竖屏、横屏、竖转横、留白、底色、铺底、vertical、vertical video、background、aspect ratio',
             'effect:portrait_blur effect:gradient_color effect:solid_color'),
    '照片': ('图片、静态图、截图、让图片动起来、photo、picture、still image、slideshow',
             'effect:slow_zoom look:instant effect:motion_tween transition:frame_wipe transition:page_peel'),
    '文字': ('标题、大字、片头、片尾、开场、text、title、typography、intro、outro',
             'effect:elastic_pop effect:kinetic_growth effect:text_grow effect:text_morph'),
    # ---- styles
    '科技': ('科幻、赛博朋克、赛博、未来感、全息、霓虹、数据感、tech、technology、sci-fi、cyberpunk、cyber、neon、hologram、futuristic、digital',
             'effect:edge_glow look:cyber-neon transition:neon_wipe effect:rgb_split look:synthwave effect:digital_glitch transition:stripe '
             'look:rain-street effect:chromatic_lens effect:crt transition:phosphor effect:pixel_sort'),
    '故障': ('花屏、信号不良、信号中断、信号差、电视雪花、雪花屏、杂讯、卡顿、死机、黑客、断线、掉线、坏掉、glitch、glitchy、broken、lag、hacker、hacked、error、signal lost',
             'effect:digital_glitch transition:impact_glitch effect:jlitch effect:rgb_jitter effect:datamosh transition:impact_chaos '
             'effect:tracking effect:jpeg_glitch effect:pixel_sort transition:tv_power effect:interlace transition:glass'),
    '复古': ('怀旧、年代感、旧时代、老照片、磁带、录影带、八十年代、九十年代、retro、vintage、old movie、old photo、old school、oldschool、80s、90s、analog',
             'effect:vhs look:old-tape effect:old_film transition:vhs_damage look:faded-vintage effect:crt effect:film_grain look:home-movie '
             'transition:grunge effect:sepia look:seventies transition:film_burn look:instant effect:interlace look:selenium '
             'transition:light_leaks transition:film_roll'),
    '电影感': ('大片、大片感、胶片、质感、高级感、氛围感、cinematic、movie、movie look、film look、filmic',
               'look:teal-orange effect:teal_orange look:blockbuster effect:vignette transition:film_dissolve look:film-warm effect:film_grain '
               'look:night-city transition:dip_black look:desert look:print-warm look:print-cool look:slide look:negative look:tungsten '
               'look:cross-process effect:bleach'),
    '漫画': ('动漫、二次元、卡通、手绘、线稿、海报、波普、anime、comic、comics、manga、cartoon、drawing、hand drawn、pop art、poster',
             'effect:pencil effect:halftone effect:edge_ink effect:furikake effect:posterize transition:shape_dissolve look:sakura '
             'transition:star_wipe effect:duotone effect:emboss'),
    '黑白': ('黑白照片、单色、没有颜色、black and white、monochrome、grayscale、bw、desaturate',
             'effect:mono look:mono-punch look:silver look:noir look:red-filter look:selenium'),
    '清新': ('小清新、日系、夏天、春天、干净、明亮、通透、fresh、clean、bright、summer、spring',
             'look:fresh-japan look:clean-pop look:airy look:seaside look:milk-tea look:sakura'),
    '夜晚': ('黑夜、晚上、夜景、深夜、月光、night、midnight、moonlight',
             'look:night-city look:cold-blue effect:cool look:rain-street look:tungsten look:print-cool'),
    '水波': ('水下、水里、海浪、波浪、波动、流动、water、underwater、wave、wavy、sea、ocean',
             'effect:wave_warp effect:ripple transition:liquid effect:wave_warp_pro transition:wave_wipe look:seaside effect:turbulent_displace '
             'transition:shape_flow'),
    '火热': ('高温、热浪、沙漠、燃烧、烧起来、岩浆、heat、hot、burn、desert、lava',
             'effect:heat_haze transition:film_burn effect:warm transition:burn_chroma look:desert transition:burn_white transition:burn_alpha'),
    '光效': ('光、发光、灯光、阳光、闪光、闪亮、黄昏、夕阳、日落、神圣、圣光、光芒、光束、light、glow、shine、shiny、sparkle、holy、sunlight、sunset',
             'effect:glow_pro effect:rays_fx transition:impact_flash effect:bloom look:golden-hour transition:flare effect:light_leak_fx '
             'transition:light_sweep transition:rays effect:edge_glow transition:glow_transition look:stage transition:light_leaks '
             'transition:chroma_leaks transition:solar_transition'),
}

# What an AI may ask for and the lists do not have: first that it is not there, then what comes near or which tool does it.
ABSENT: dict[str, str] = {
    '速度线、集中线、speed lines、speed line、action lines':
        '没有速度线和集中线。最接近的是 zoom_blur_fx：画面从中心往外冲。',
    '下雨、大雨、暴雨、雨滴、雨水、雨、rain、raindrops':
        '没有下雨。用户有下雨的素材就用 add_overlay_clip 叠上去，黑底的再用 set_blend_mode 设成滤色。只要雨夜的颜色，有调色 rain-street。',
    '下雪、大雪、雪花、飘雪、雪、snow、snowfall、snowflake':
        '没有下雪。用户有下雪的素材就用 add_overlay_clip 叠上去，黑底的再用 set_blend_mode 设成滤色。',
    '火焰、着火、起火、大火、火、fire、flame':
        '没有火焰。剪接点上有带火边的转场 film_burn、burn_chroma，热浪扭曲有 heat_haze。真的火要用户给素材，用 add_overlay_clip 叠上去。',
    '闪电、雷电、打雷、电流、lightning、thunder':
        '没有闪电。用户有素材就用 add_overlay_clip 叠上去；只要亮一下，用 add_effect 的 solid_color，放 0.1 秒。',
    '烟花、礼花、彩带、fireworks、firework、streamers':
        '没有烟花和彩带。庆祝可以用 furikake（撒下星星和小贴纸）或 particular（粒子喷出来）。',
    '烟雾、浓雾、雾气、起雾、雾、smoke、fog、mist':
        '没有烟雾。用户有素材就用 add_overlay_clip 叠上去。',
    '爱心、心形、红心、heart、hearts':
        '没有爱心。furikake 撒的是星星、菱形和笑脸；要爱心就用 add_overlay_clip 放用户的图片。',
    '光斑、散景、bokeh':
        '没有光斑。让亮的地方发光有 bloom、glow_pro。',
    '取景框、录像框、监控、夜视、瞄准镜、准星、viewfinder、cctv、surveillance、night vision、crosshair':
        '没有取景框、监控和瞄准镜的画面。老电视有 crt，录像带有 vhs。',
    '灵魂出窍、灵魂、分身、soul':
        '没有灵魂出窍。身后拖重影有 echo_trail。',
    '眨眼、睁眼、闭眼、blink':
        '没有眨眼。剪接点上可以用 dip_black（暗一下再亮）。',
    '箭头、红圈、圆圈、圈出来、圈起来、画圈、边框、标注、arrow、circle、red circle、callout、border':
        '没有箭头、圆圈和边框。要人看清一处，用 camera_move 推近，或用 add_effect 的 region 压暗别处。真要图形就用 add_overlay_clip 放透明底的图片。',
    '表情、表情包、贴纸、贴图、对话框、气泡、问号、感叹号、emoji、sticker、speech bubble':
        '贴图不在这里：用 add_overlay_clip 放用户的图片。',
    '倒计时、计时器、countdown、timer':
        '没有倒计时。用户有素材就用 add_overlay_clip 叠上去。',
    '抖音、tiktok':
        '没有叫「抖音」的效果。红蓝错开是 rgb_split，错开还在抖是 rgb_jitter。',
    '倒放、倒带、倒转、倒序、时间倒流、reverse、rewind':
        '没有倒放，窗口里也没有。只要录像带的感觉，有 vhs、tracking。',
    '防抖、去抖、稳定画面、stabilize、stabilization':
        '没有防抖。',
    '推近、拉近、推进、放大、特写、拉远、拉开、缩小、缩放、变焦、平移、运镜、摇镜、zoom、zoom in、zoom out、push in、pull out、'
    'close up、closeup、magnify、pan、camera move、camera movement':
        '推近、放大、拉远、平移不是效果：用 camera_move。只有剪接点上的转场在这里：impact_zoom（冲近）、pull_motion（拉远）。',
    '慢动作、慢镜头、慢放、减速、加速、快放、快进、快转、倍速、变速、调速、变速曲线、曲线变速、子弹时间、缩时、slow motion、slow mo、slowmo、slow down、'
    'speed up、fast forward、speed ramp、timelapse、bullet time':
        '快慢不是效果：用 set_clip_speed 设一个固定的倍数。没有忽快忽慢的变速曲线。',
    '定格、停格、静帧、静止帧、冻结、冻结帧、freeze、freeze frame、still frame':
        '定格没有工具，要用户自己做：在剪辑窗口右键片段，选「静止帧」。',
    '分屏、画中画、子母画面、分割画面、小窗、前后对比、split screen、splitscreen、picture in picture、pip':
        '分屏和画中画不是效果：用 set_clip_transform 把上面那个片段缩小、移到一边（scale_x、scale_y、position_x、position_y）。',
    '混合模式、混合方式、滤色、正片叠底、blend mode、blending mode':
        '混合方式不是效果：用 set_blend_mode。',
    '淡入、淡出、渐显、渐隐、fade in、fade out':
        '片段自己的淡入、淡出用 set_fade。两个镜头之间的叠化在这里：impact_dissolve。',
    '抠像、抠图、绿幕、去背景、换背景、green screen、chroma key、remove background':
        '抠像没有工具，要用户自己做：视频页的「绿幕抠像」。',
    '字幕、花字、字幕动画、字幕动效、打字机、subtitle、subtitles、caption、captions、typewriter':
        '字幕不用这里的效果：样子用 set_caption_style，花字用 plan_huazi。字幕的入场和出场动画要用户在动效页选。',
    '音效、声音、音乐、配乐、背景音乐、sound、sound effect、sfx、music、bgm':
        '声音不在这里：先用 list_sounds 看有哪些，再用 add_sounds 放上去。',
}

# How to get something out of what the lists do have: the effect for it, and how.
TIPS: dict[str, tuple[str, str]] = {
    '打码、马赛克、遮脸、挡脸、遮住、挡住、盖住、隐私、censor、mosaic、pixelate、blur face':
        ('mosaic', '只盖一处（一张脸、一个名字），要给 add_effect 加 region；不加就盖住整个画面。盖的地方不会跟着人移动。'),
    '聚光灯、压暗四周、压暗周围、只亮一处、突出、spotlight':
        ('solid_color', '聚光灯：add_effect 用 solid_color，params 给 color="#000000"、mix=0.6，region 圈住要亮的地方并给 outside=true，别处就暗下来。'),
    '黑边、上下黑边、电影黑边、宽银幕、遮幅、letterbox、black bars、cinematic bars':
        ('solid_color', '上下黑边：add_effect 用 solid_color，params={"color": "#000000"}，region={"shape": "rect", "x": 0.5, "y": 0.5, "w": 1, "h": 0.76, "feather": 0, "outside": true}。'),
    '虚化背景、背景虚化、模糊背景、虚化外圈、虚化周围、blur background、background blur、blur the background':
        ('gaussian_blur', '只虚化主角以外的地方：add_effect 用 gaussian_blur，region 圈住主角并给 outside=true。portrait_blur 只给竖屏画面补两边。'),
    '闪白、闪红、红屏、变红、闪一下、闪屏、警报、flash、white flash、red flash、screen flash、flash red':
        ('solid_color', '不在剪接点上闪一下：add_effect 用 solid_color，放 0.1–0.2 秒，fade_out_s 收掉。闪白 color="#ffffff"；受伤闪红 color="#ff0000"、mix=0.35。'),
    '压暗、变暗、调暗、暗一点、darken、darker、dim':
        ('solid_color', '整体压暗：add_effect 用 solid_color，params 给 color="#000000"、mix=0.3，或 grade_clip 的 exposure 给负数。效果 exposure 只会变亮。'),
}


def members(use) -> list[tuple[str, str]]:
    """``(kind, id)`` of what suits a use, best first."""
    return [tuple(member.split(':')) for member in USES[use][1].split()]


@lru_cache(maxsize=1)
def _by_member():
    found = {}
    for use in USES:
        for place, member in enumerate(members(use)):
            found.setdefault(member, []).append((place, use))
    return {member: [use for _place, use in sorted(uses, key=lambda row: row[0])] for member, uses in found.items()}


def uses_of(kind, id) -> list[str]:
    """What one of them is good for, the use it suits best first."""
    return _by_member().get((kind, id), [])
