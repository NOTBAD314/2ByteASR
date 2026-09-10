---
name: 2byteskill
description: 为2ByteASR创建AI字幕视觉方向、静态英雄帧和确定性主题动画，核对Studio、HTML与视频导出；不用于ASR断句或普通整片剪辑。
---

# 2ByteASR 字幕设计与动画

本skill于2026-09-10按用户要求新建，不冒充先前存在的原skill。来源为项目subtitle-theme-aesthetics、HyperFrames官方captions/typography/motion-principles/dynamic-techniques/house-style与GSAP规范、Remotion官方captions/display-captions/markup/interactivity。采用规则与冲突审计在仓库`docs/exec-plans/active/2026-09-10-progressive-filmstrip-v2-theme-runtime.md`（完成后在completed同名文件）。

## 视觉先行

主题目录先写DESIGN.md：核心隐喻、稳定时整体轮廓、主次关系、字体角色、3–5色职责、材质、Build/Breathe/Resolve节奏、禁止项、每个装饰为何与内容有关。不能解释语义的装饰删除。

新方向先做三个真正不同的静态英雄帧，在实际游戏及浅/深背景以最终尺寸检查。区别来自字形、构图重心、留白、材质及主题元素如何参与文字，不能只是换图标或颜色。修改已选方向不必重做三方案。

中文先清晰，再风格化。扫描本地字体覆盖并截图比较；一个主要表现字体，UI字体仅补缺字。字重、字宽、字距和关键词切面服务于内容；不把每字切碎、不让吉祥物遮字。

## 单一时间系统

新HTML主题优先用HyperFrames兼容的一个paused GSAP timeline，注册window.__timelines。静态HTML/CSS定义英雄帧，结构化MotionSpec经统一编译器建立有限动作；Studio的PlaybackClock和Remotion的frame/fps只提供相同seek时间，不另写动画。

placement宿主只拥有用户位置/缩放/旋转，内部motion层拥有动作，内容层拥有文字，遵守ADR-0018。禁止主题改宿主、CSS animation/transition/keyframes、无限repeat、随机数、墙钟及同元素同属性竞争。任意前后seek结果一致，换cue销毁旧实例，结束确定性清除。

任务明确选Remotion为权威时，预览/导出共用React组件，以useCurrentFrame/interpolate/spring驱动并保持可交互结构；不要同时维护GSAP/CSS另一时钟。旧CSS主题兼容读取不代表允许新生成物继续使用旧时序。

## 内容与动作

Build按视觉重要性建立主题动作；Breathe文字稳定，只允许一个有意义且有限的环境动作；Resolve更快、更明确。短cue压缩动作并保留阅读时间。静止可成为设计的一部分。

不默认逐字弹跳、整行缩放、小图标摇摆、无限呼吸/高光、随机雪花、通用粒子和描边/阴影/发光三重堆叠。HyperFrames整屏广告的装饰数量/满画面/所有元素环境动作不机械套到透明字幕；项目70/25/5用于控制颜色职责，不强迫所有题材使用暗色主体。

## 实屏验收

保存入场/英雄/稳定/出场与浅/深/实际游戏背景截图，GPT亲自看图。逐项判断文字是否主体、是否仍像小贴纸配普通字、单色轮廓是否独特、去动画是否成立、字体有无性格、动作有无语义、是否有无关装饰、三秒能否读清。关键项失败定向返修，不用总分平均放行、不冒称真人批准。

使用已授权Provider实现并进行具体问题驱动的局部返修，最多三轮，仍接近失败样本则换方向；不扩展Provider工具权限，不读取凭据。

运行对应版本的HyperFrames lint、validate/check、inspect、animation map并查看结果，未执行不算通过。验证长中文、短cue、确定性、透明边界；Studio拖动/play/seek/重开、独立HTML和真实编码视频对照同一主题及placement。公开实测差异和未完成项。
