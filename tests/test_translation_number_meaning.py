"""Numbers in a translation are compared by what they mean (issue #28, 2026-12-23).

``compare`` says same, changed or unsure. The tables hold the forms the issue asked for and real caption wording;
the generator writes one amount in two languages in every way it knows and checks both kinds of mistake.
Rows: ``source[:target] text→translation``; the target is Chinese when it is not named.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
import random
import time

import pytest

from twobyteasr.subtitle_rules.subtitle_translation import check_numbers, number_detail, validate_translation
from twobyteasr.subtitle_rules.translation_fidelity import CHANGED, SAME, UNSURE, compare, only_amounts, stated

EQUAL = '''
ja 12月→十二月
ja １２月→12月
ja 2026年12月23日→2026年十二月二十三日
ja 午後3時→下午3点
ja 午後3時→15点
ja 2時間半→两个半小时
ja 30分→半小时
ja 1時間30分→90分钟
ja 3分の1→三分之一
ja 100億→100亿
ja 1億2500万→1.25亿
ja 1万5000円→1.5万日元
ja 100連→一百抽
ja 第3章→第三章
ja 2回目→第二次
ja 1人で→独自
ja 一番好き→最喜欢
ja もう一回→再来一次
ja 二度と→再也
ja 一緒に→一起
ja 一応→姑且
ja 一体何→到底是什么
ja 一切ない→完全没有
ja 10割→百分之百
ja 半分→一半
ja 数十人→几十人
en 1.5 million→150万
en 10 billion→100亿
en half an hour→半小时
en December→十二月
en one more time→再来一次
en first place→第一名
en 24/7→全天候
en 3 out of 10→十个里有三个
'''

NEVER = '''
ja 12月→11月
ja 12月→12日
ja 100億→10亿
ja 100日元→100人民币
ja 1~3人→13人
ja 3~4人→34人
ja 1.5→15
ja -10→10
ja 0.1%→1%
ja 2026年→2025年
zh:ja 下午3点→午前3時
ja 午後3時→凌晨3点
ja 3分間→3小时
zh:en 3分钟→3 hours
ja 100連→10抽
ja Aは3個、Bは5個→A有5个、B有3个
'''

IN_SENTENCES = '''
ja 今日は12月です→今天是十二月
ja 12月になったら配信します→到了十二月就会开播
ja 12月。→十二月。
ja 午後3時に集合ね→下午三点集合哦
ja 午後3時に集合ね→15点集合哦
ja あと2時間半あるから→还有两个半小时呢
ja 30分待って→等我半小时
ja 1時間30分かかった→花了90分钟
ja 1時間30分かかった→花了一个半小时
ja 1人でやってる→我一个人在玩
ja 1人でやってる→自己单独在打
ja 3人で行こう→咱们三个人去吧
ja 1人だけ残った→只剩下一个人
ja 2人とも強い→他们俩都很强
ja 100%そうだね→绝对是这样
ja 100%そうだね→百分百是这样
ja 1回だけやらせて→就让我来一次
ja 1つください→给我一个
ja 5月5日は子供の日→5月5号是儿童节
ja 20歳になった→满二十岁了
ja 1日中寝てた→睡了一整天
ja 1位取った→拿了第一
ja 1位取った→拿到冠军了
ja 2位だった→是第二名
ja 1番好き→最喜欢
ja 3時→三点
ja 3時半→三点半
ja 3時30分→3点半
ja 4:30→四点半
ja 10時10分→十点十分
ja 2:45に始まる→两点四十五分开始
ja 50/50→五五开
ja 3対2で勝った→3比2赢了
ja 1対1やろう→来单挑吧
ja 2倍になった→翻倍了
ja 10分の1→十分之一
ja 3月→三月份
ja 60秒→一分钟
ja 24時間→一整天
ja 1年→一年
ja 平成30年→平成三十年
ja 平成30年→2018年
ja 1.5倍→1.5倍
ja 5割→五成
ja 5割→50%
ja 1割くらい→大概10%
ja 百円→一百日元
ja 千円札→一千日元的钞票
ja 三月七が来た→三月七来了
ja 八重神子が強い→八重神子好强
ja 2、3人いればいい→有两三个人就行
ja 2、30分かかる→要花二三十分钟
ja 十分だと思う→我觉得足够了
ja 7日間→七天
ja 1週間→七天
ja 1週間→一周
ja 半年ぶり→时隔半年
ja 3ヶ月→三个月
ja 3か月後→三个月后
ja 第2回戦→第二轮
ja 3話→第三集
ja 5000兆円欲しい→想要5000兆日元
ja 1000万人突破→突破一千万人
ja HP50%以下→HP低于50%
ja HP半分→血量一半
ja レベル50→50级
ja Lv.80→80级
ja 残り3人→还剩三个人
ja 残り10秒→还剩十秒
ja あと5分で始まる→还有五分钟开始
ja 9時から始めます→9点开始
ja 夜9時から→晚上九点开始
ja 朝6時→早上六点
ja 深夜2時→凌晨2点
ja 深夜2時→半夜两点
ja 0時→零点
ja 12時→中午十二点
ja 25時→凌晨一点
ja 3分の2→三分之二
ja 1/3→三分之一
ja 10連で2枚抜き→十连出了两张
ja 80連目で出た→第80抽出了
ja 80連目で出た→80抽的时候出了
ja 初めて→第一次
ja 2024年に始めた→2024年开始的
ja ver5.3→5.3版本
ja バージョン2.0→2.0版本
ja 第五人格→第五人格
ja 1000円→一千日元
ja 8割引→两折
ja 20%オフ→八折
ja 二人で→两个人
ja 二人とも→两个人都
ja 百倍強い→强一百倍
ja 何十回もやった→打了几十次
ja 何百回→几百次
ja 1、2、3→一、二、三
ja 3、2、1→三二一
ja 12/23→12月23日
ja 8/10→8月10日
ja 10点満点→满分10分
ja 10点満点中8点→满分10分得8分
ja 100点→一百分
ja 5階→五楼
ja 1階→一楼
ja 3D→3D
ja 4K→4K
ja 1万人→一万人
ja 6000万再生→6000万播放
ja 200個→两百个
ja 250個→两百五十个
ja 1500→一千五
ja 12000→一万二
ja 1億→一个亿
ja マイナス10度→零下10度
ja 気温-5度→零下五度
ja 3泊4日→四天三夜
ja 1日3回→一天三次
ja 1日1回→每天一次
ja 週3回→每周三次
ja 週に2回→一周两次
ja 毎日10時間→每天10小时
ja 2026年12月→2026年12月
ja 令和8年→令和八年
ja 10人中3人→十个人里有三个
ja 10回に1回→十次里有一次
ja 1000人以上→超过1000人
ja 約300人→大约三百人
ja 数百人→几百人
ja 数時間→几个小时
ja 3本勝負→三局两胜
ja 2本先取→先拿两局
ja 1ヶ月→一个月
ja 半日→半天
ja 1分半→一分半
ja 1分30秒→90秒
ja 1分30秒→一分半
ja 72時間→三天
ja 7時間→七个小时
en I have 3 apples→我有三个苹果
en I have three apples→我有3个苹果
en at 3 pm→下午三点
en at 3:30 pm→下午三点半
en half past three→三点半
en twenty-five percent→25%
en a quarter→四分之一
en two and a half hours→两个半小时
en an hour and a half→一个半小时
en twice→两次
en a dozen eggs→十二个鸡蛋
en hundreds of people→几百人
en dozens of times→几十次
en I'm 20 years old→我20岁
en December 23rd, 2026→2026年12月23日
en 23 December→12月23日
en see you Monday→周一见
en for the third time→第三次
en the 2nd round→第二轮
en Chapter 3→第三章
en 10x stronger→强十倍
en 50% off→五折
en 50% off→打五折
en ten thousand yen→一万日元
en $20→20美元
en 20 bucks→20美元
en 20 bucks→二十块
en one in ten→十个里有一个
en nineteen ninety-eight→1998年
en three two one go→三二一开始
en 1 to 3 people→1到3个人
en two or three days→两三天
en five minutes→5分钟
en a hundred bucks→一百美元
en 2K→两千
en the 90s→90年代
ko 12월→十二月
ko 오후 3시→下午三点
ko 오후 세 시→下午3点
ko 두 시간 반→两个半小时
ko 30분→半小时
ko 100억→一百亿
ko 1억 2500만→1.25亿
ko 만 원→一万韩元
ko 5만원→五万韩元
ko 세 명→三个人
ko 3명→三个人
ko 두 번째→第二次
ko 한 번 더→再来一次
ko 혼자→一个人
ko 스무 살→二十岁
ko 삼십 분→30分钟
ko 삼월 오일→三月五日
ko 십이월→12月
ko 50퍼센트→一半
ko 3분의 1→三分之一
ko 수십 명→几十人
ko 2026년 12월 23일→2026年12月23日
ko 월요일→星期一
ko 1시간 30분→90分钟
ko 열 개 중에 세 개→十个里有三个
ko 제3장→第三章
zh:en 十二月→December
zh:en 下午3点→3 pm
zh:en 下午三点→15:00
zh:en 100亿→10 billion
zh:en 一万五千日元→15,000 yen
zh:en 两个半小时→two and a half hours
zh:en 半小时→half an hour
zh:en 三分之一→one third
zh:en 第三章→Chapter 3
zh:en 第二次→the second time
zh:en 三个苹果→three apples
zh:en 一个人→alone
zh:en 150万→1.5 million
zh:en 八折→20% off
zh:en 几十人→dozens of people
zh:en 2026年12月23日→December 23, 2026
zh:en 周一→Monday
zh:en 二十岁→20 years old
zh:en 十个里有三个→3 out of 10
zh:en 一分钟→a minute
zh:en 百分之五十→50%
zh:en 五五开→50/50
zh:ja 十二月→12月
zh:ja 下午三点→15時
zh:ja 两个半小时→2時間半
zh:ja 一百抽→100連
zh:ja 第二次→2回目
zh:ja 三个人→3人
zh:ja 二十岁→20歳
zh:ja 三成→3割
zh:ja 八折→2割引
zh:ja 1.5万日元→1万5000円
zh:ko 十二月→12월
zh:ko 三个人→세 명
zh:ko 下午三点→오후 3시
zh:ko 一百亿→100억
zh:ko 两个半小时→2시간 반
zh:ko 第二次→두 번째
ja:en 12月→December
ja:en 午後3時→3 p.m.
ja:en 100億円→10 billion yen
ja:en 3人→three people
ja:en 1万→10,000
ja:en 2時間半→2.5 hours
ja:en 3割→30%
ja:en もう一回→One more time
ja:en 20歳→20 years old
ja:ko 12月→12월
ja:ko 3人→세 명
ja:ko 100億→100억
ja:ko 2時間→두 시간
it siamo al giro 49→现在是第49圈
de Dezember→十二月
de 23. Dezember 2026→2026年12月23日
fr 1,5 million→150万
es 100 euros→100欧元
es dos horas→两个小时
ru 5 тысяч рублей→五千卢布
pt 10%→百分之十
zh:de 十二月→Dezember
zh:fr 100欧元→100 euros
zh:es 一百五十万→1,5 millones
zh:it 三个小时→tre ore
zh:ru 十二月二十三日→23 декабря
'''

WRONG = '''
ja 3人で行こう→咱们四个人去吧
ja 午後3時に集合→下午四点集合
ja 午前3時→下午3点
ja 100%→10%
ja 1000円→1000美元
ja 1000円→一万日元
ja 5割→五折扣50元
ja 30分→30小时
ja 2時間半→三个半小时
ja 第3章→第四章
ja 2回目→第三次
ja 3個と5個→三个和六个
ja 100人→一千人
ja 20歳→30岁
ja 1億2500万→12.5亿
ja 3分の1→三分之二
ja 2位→第一名
ja 5月→六月
ja 5月5日→5月6日
ja 1日3回→一天两次
ja 3泊4日→三天两夜
ja 数十人→几百人
ja -5度→5度
ja 10人中3人→十个人里有五个
ja 残り10秒→还剩五秒
ja 3倍→两倍
ja 80%→十八%
ja 7時半→七点
ja 8割引→八折
ja 2倍→一半
en three apples→四个苹果
en 1.5 million→15万
en half an hour→一个半小时
en December→十一月
en 3 pm→凌晨三点
en $100→100日元
en fifteen→五十
en 50%→15%
en the third time→第二次
en 10 minutes→10小时
ko 12월→11月
ko 세 명→四个人
ko 오후 3시→凌晨3点
ko 100억→10亿
ko 5만원→5万日元
zh:en 三个人→four people
zh:en 十二月→November
zh:en 1.5万日元→1,500 yen
zh:en 下午3点→3 am
zh:ja 三天→3時間
zh:ja 一百抽→10連
zh:ko 三个人→네 명
it 49→五十
it 3 ore→三天
de 100 Euro→100美元
ja 1~3人→三个人
ja 赤3個、青5個→红五个、蓝三个
ja りんご3個、みかん5個→苹果5个、橘子3个
ja Aが3点Bが5点→A得5分B得3分
ja 今日はいい天気→今天有百分之五十的概率下雨
'''

WORDS = '''
ja 一気に行こう→一口气冲过去
ja 一瞬で終わった→一瞬间就结束了
ja 一旦戻ろう→先回去吧
ja 一般的にはそう→一般来说是这样
ja 万が一のために→以防万一
ja 八つ当たりしないで→别拿我撒气
ja 二の次だよ→那是次要的
ja 一石二鳥だね→一石二鸟呢
ja 十人十色→十人十色
ja 十人十色→人各有所好
ja 七転び八起き→百折不挠
ja 三日坊主→三天打鱼两天晒网
ja 三日坊主→三分钟热度
ja 千里の道も一歩から→千里之行始于足下
ja 百も承知→我心里有数
ja 百聞は一見に如かず→百闻不如一见
ja 四苦八苦してる→费了好大劲
ja 一か八か→赌一把
ja 五分五分だな→一半一半吧
ja 九分九厘勝ち→十有八九赢了
ja ありがとう！→谢谢！
ja ありがとう→万分感谢
ja めっちゃ嬉しい→一百个开心
ja ちょっと待って→等一下
ja ちょっと待って→等我一分钟
ja ちょっと待って→稍等一会儿
ja 少しだけ→就一点点
ja みんな来て→大家一起来
ja 誰か助けて→有没有人救救我
ja やっと終わった→终于打完一局了
ja 一つ聞いていい？→能问你件事吗
ja 一つもない→一个都没有
ja 一個もない→一个也没有
ja 一回も勝てない→一次都赢不了
ja 一人もいない→一个人都没有
ja 一人一人→每个人
ja 一個ずつ→一个一个来
ja 一日中→一整天
ja 一年ぶり→时隔一年
ja 三人称視点→第三人称视角
ja 一人称視点→第一人称视角
ja 二次元が好き→喜欢二次元
ja 三次元→三次元
ja 四天王に挑む→挑战四天王
ja 四季→四季
ja 五感→五感
ja 五条悟→五条悟
ja 三国志→三国志
ja 六本木に行った→去了六本木
ja 八王子→八王子
ja 九州の人→九州人
ja 四国→四国
ja 千葉→千叶
ja 三重県→三重县
ja 新宿二丁目→新宿二丁目
ja 二階堂さん→二阶堂先生
ja 三田さん→三田
ja 一郎→一郎
ja 五十嵐さん→五十岚
ja 一ノ瀬→一之濑
ja 百合が好き→喜欢百合
ja 万引き→偷东西
ja 十字架→十字架
ja 三角関係→三角关系
ja 二刀流→二刀流
ja 二面性→两面性
ja 二重人格→双重人格
ja 二者択一→二选一
ja 三位一体→三位一体
ja 三日月→月牙
ja 二日酔い→宿醉
ja 二日酔いだ→宿醉了
ja 八百屋→蔬菜店
ja 一匹狼→独狼
ja 一筋縄ではいかない→没那么简单
ja 一生懸命→拼命
ja 一期一会→一期一会
ja 一発で→一发入魂
ja 一発で当てた→一下就打中了
ja 一撃→一击
ja 一撃で倒した→一击就打倒了
ja 二撃→两击
ja もう一つ→再来一个
ja もう一個→再来一个
ja もう一人→还有一个人
ja もう一杯→再来一杯
ja もう1回→再一次
ja あと一回→最后一次
ja あと1つ→还差一个
ja 次の一手→下一步
ja 2つ目→第二个
ja 2人目→第二个人
ja 3つ→三个
ja 3つある→有三个
ja 二つに一つ→二选一
ja 1on1しよう→来1v1
ja 1vs1→一对一
ja 5vs5→5v5
ja 5対5→五对五
ja 2段ジャンプ→二段跳
ja 3倍速→3倍速
ja 4人パーティー→四人小队
ja 4人→四个人
ja 5人組→五人组
ja 1日→1号
ja 1日→一天
ja 12月1日→12月1号
ja 20日→20号
ja 5日間→五天
ja 5分前→五分钟前
ja 5分前→提前五分钟
ja 2周目→二周目
ja 2周目→第二轮
ja 3年目→第三年
ja 3年生→三年级
ja 高校3年生→高三学生
ja 中学2年→初二
ja 中二病→中二病
ja 1年生→一年级
ja 1000回やった→打了一千次
ja 100時間遊んだ→玩了一百个小时
ja 3000円くらい→三千日元左右
ja 1円もない→一分钱都没有
ja 1ミリも動かない→一动不动
ja 1mmも思ってない→完全没想过
ja 1文字→一个字
ja 5文字→五个字
ja 2択→二选一
ja 3択→三选一
ja 2択だな→二选一呢
ja 0点→零分
ja 0から始める→从零开始
ja ゼロから→从零开始
ja 0→零
ja 100点満点→满分
ja 100点満点！→满分！
ja 満点→满分100分
ja 100%→百分百
ja 120%の力→120%的力量
ja 99%→百分之九十九
ja 99.9%→99.9%
ja 9割9分→百分之九十九
ja 半々→一半一半
ja 半分こ→一人一半
ja 半分くらい→差不多一半
ja 半額→半价
ja 倍返し→加倍奉还
ja 何倍も→好几倍
ja 一段落→告一段落
ja 1段落ついた→告一段落
ja 十連→十连
ja 10連ガチャ→十连抽
ja 10連ガチャ→抽十次
ja 天井まで80連→保底要80抽
ja すり抜け3回目→第三次歪了
ja ☆5→五星
ja 星5→五星
ja 星5キャラ→五星角色
ja ★5出た→出五星了
ja 5つ星→五星
ja 4凸→四命
ja 完凸→满命
ja 6凸した→六命了
ja 2凸→二命
ja 1凸→一命
ja 2凸1餅→二命一精
ja LV90→90级
ja 90レベ→90级
ja 会心率80%→暴击率80%
ja 攻撃力3000→攻击力3000
ja 10万ダメージ→10万伤害
ja 百万ダメージ→百万伤害
ja 1フレーム→1帧
ja 60fps→60帧
ja 144Hz→144Hz
ja 16時間配信→16小时直播
ja 24時間配信→24小时直播
ja 24時間配信→直播一整天
ja 8時間寝た→睡了八个小时
ja 5時起き→五点起床
ja 7時に起きた→七点起床
ja 夜の10時→晚上十点
ja 朝の5時まで→到早上五点
ja 19時から→晚上七点开始
ja 19時から→19点开始
ja 21時→晚上9点
ja 21時→21点
ja 20時30分→晚上八点半
ja 明日の15時→明天下午三点
ja 正午→中午十二点
ja 午前0時→凌晨零点
ja 午前0時→零点
ja 午後12時→中午十二点
ja 3時のおやつ→下午茶
ja 四六時中→一天到晚
ja 十五夜→中秋节
ja 七夕→七夕
ja 月1回→每月一次
ja 毎週月曜日→每周一
ja 土日→周末
ja 土日→周六周日
ja 1月1日→元旦
ja 12月25日→圣诞节
ja 12月24日→平安夜
ja 2月14日→情人节
ja 10月31日→万圣节
ja 今月の3日→这个月3号
ja 来月10日→下个月十号
ja 2020年代→2020年代
ja 90年代→九十年代
ja 80年代→八十年代
ja 21世紀→21世纪
ja 20世紀→二十世纪
ja 17歳→十七岁
ja 17才→十七岁
ja 永遠の17歳→永远的十七岁
ja 二十歳→二十岁
ja はたち→二十岁
ja 30代→三十多岁
ja 20代→二十多岁
ja 身長160cm→身高一米六
ja 160センチ→160厘米
ja 体重50キロ→体重50公斤
ja 5キロ痩せた→瘦了10斤
ja 時速100キロ→时速100公里
ja 10キロ走った→跑了十公里
ja 3メートル→三米
ja 40度の熱→发烧40度
ja 180度→一百八十度
ja 360度→360度
ja 震度3→震度3
ja マグニチュード7.1→7.1级
ja 第1位→第一名
ja 1等賞→一等奖
ja 1着→第一名
ja 3連勝→三连胜
ja 5連敗→五连败
ja 3勝2敗→三胜两负
ja 3キル→三杀
ja 2キル→双杀
ja 10キル→十杀
ja 残機1→还剩一条命
ja HP1→1点血
ja HP1残った→剩一滴血
ja P5→P5
ja FF14→FF14
ja PS5→PS5
ja 鬼滅の刃3期→鬼灭之刃第三季
ja 第2期→第二季
ja 2期→第二季
ja 12話→第12集
ja 3巻→第三卷
ja 10周年→十周年
ja 1周年→一周年
ja 3周年→三周年
ja 1.5周年→1.5周年
ja 登録者10万人→十万订阅
ja 同接1万→同时在线一万
ja 100回→100次
ja 百回→一百次
ja 千回→一千次
ja 何回も→好多次
ja 何回も→无数次
ja 何百回も→几百次
ja 二、三回→两三次
ja 2〜3回→两三次
ja 2〜3日→两三天
ja 5〜6人→五六个人
ja 10〜20分→十到二十分钟
ja 10～20分→10~20分钟
ja 3時〜5時→三点到五点
ja 1人2個まで→每人限两个
ja 1人1つ→一人一个
ja 一人3個→每人三个
ja 3個セット→三件套
ja 3点セット→三件套
ja 4級→四级
ja 2級→二级
ja 英検2級→英检2级
ja 1丁目→一丁目
ja 105号室→105号房
ja 3番→三号
ja 3番目→第三个
ja 3番手→第三个
ja 1番目→第一个
ja 1番最初→最开始
ja 一番最初に→最开始的时候
ja 一番→最
ja 2番目に好き→第二喜欢
ja 世界で一番→世界第一
ja 日本で3番目→日本第三
ja 3位→第三名
ja 3位→第三
ja 2着→第二
ja 110番→110
ja 119番→119
ja 500円玉→500日元硬币
ja 一円→一日元
ja 1000万→一千万
ja 3000万円→三千万日元
ja 2億円→两亿日元
ja 1兆円→一万亿日元
ja 10兆→十万亿
ja 1500円→一千五百日元
ja 1980円→1980日元
ja 1,980円→1980日元
ja 3万5千円→三万五千日元
ja 3万5千円→3.5万日元
ja 500ドル→500美元
ja 5ユーロ→5欧元
ja 消費税10%→消费税10%
ja 30%引き→七折
ja 3割引→七折
ja 5%オフ→九五折
ja 半分以上→一半以上
ja 3分の1以下→不到三分之一
ja 2分の1→二分之一
ja 二分の一→一半
ja 0.5→0.5
ja 0.5秒→0.5秒
ja 0.5秒→半秒
ja 小数点第二位→小数点后第二位
ja マイナス5→-5
ja -5→负5
ja −5→-5
ja 1+1→1+1
ja 1たす1は2→一加一等于二
ja 2×3→2×3
ja 1、2、3、4、5→一二三四五
ja せーの、3、2、1→预备，三、二、一
ja 5、4、3、2、1→5、4、3、2、1
ja 5秒前→倒计时五秒
ja あと3日→还有三天
ja 三日後→三天后
ja 3日後→三天后
ja 3日前→三天前
ja 三日前→三天前
ja 2日連続→连续两天
ja 二日目→第二天
ja 1日目→第一天
ja 2日目→第二天
ja 翌日→第二天
ja 次の日→第二天
ja 次の日→隔天
ja 次→第二个
ja 半年→六个月
ja 1年半→一年半
ja 1年半→18个月
ja 2年ぶり→时隔两年
ja 三年間→三年
ja 数年→几年
ja 数年前→几年前
ja 数日→几天
ja 数分→几分钟
ja 数回→几次
ja 数千円→几千日元
ja 十数年→十几年
ja 十数人→十几个人
ja 何人→几个人
ja 何時→几点
ja 今何時→现在几点
ja いくつ→几个
ja 一体全体→到底
ja 一切合切→所有的一切
ja 七不思議→七大不可思议
ja 一軒家→独栋
ja 一人暮らし→独居
ja 一人っ子→独生子
ja 二人三脚→两人三脚
ja 双子→双胞胎
ja 三つ子→三胞胎
ja ダブルキル→双杀
ja トリプルキル→三杀
ja ワンチャン→说不定有机会
ja ワンチャンある→有一线机会
ja ワンパン→一拳搞定
ja ワンパンで→一拳就倒
ja ナンバーワン→第一名
ja ツーショット→合照
ja セカンド→第二
ja 100均→百元店
ja 百均→百元店
ja 100均→百元商店
ja 千円→一千日元
ja 二千円→两千日元
ja 一二三→一二三
ja 三三七拍子→三三七拍
ja 一歩→一步
ja 一歩も動けない→一步也动不了
ja 二歩→两步
ja 五・七・五→五七五
ja 三次会→第三摊
ja 二次会→二次会
ja 二次会行こう→去续摊吧
ja 十中八九→十有八九
ja 十中八九→八九不离十
ja 一長一短→各有优劣
ja 三者三様→各有不同
ja 百発百中→百发百中
ja 七三分け→三七分
ja 三食→三餐
ja 一日三食→一日三餐
ja 一日三食→一天三顿
ja 1日8時間→一天八个小时
ja 二重→双重
ja 二重→双眼皮
ja 一重→单眼皮
ja 八方塞がり→走投无路
ja 四面楚歌→四面楚歌
ja 千鳥→千鸟
ja 万歳→万岁
ja 万歳！→万岁！
ja 三振→三振
ja 三塁→三垒
ja 一塁→一垒
ja 二塁打→二垒安打
ja 9回裏→九局下半
ja 9回表→九局上半
en one of them→其中之一
en one by one→一个一个
en one day→有一天
en no one→没有人
en at one point→有一次
en a hundred percent→百分之百
en I'm 100% sure→我百分百确定
en I'm 100% sure→我非常确定
en give me five→击掌
en high five→击掌
en give me a second→等我一下
en give me two seconds→稍等一下
en first of all→首先
en first→首先
en on the other hand→另一方面
en second chance→第二次机会
en it's a two-player game→这是双人游戏
en two-player→两人
en zero→零
en from scratch→从零开始
en ground zero→归零地
en May I come in→我可以进来吗
en march on→前进
en in May→在五月
en May 5th→5月5日
en July 4→7月4日
en 1999→1999年
en in 1999→1999年
en since 2010→从2010年开始
en the 80s→80年代
en the 1980s→80年代
en the 1980s→上世纪八十年代
en 21st century→21世纪
en 10,000 people→一万人
en 1,250→1250
en a million→一百万
en a million times→一百万次
en millions of people→数百万人
en a couple of days→几天
en a couple of days→两天
en a few days→几天
en three-star→三星
en five-star character→五星角色
en level 50→50级
en 5 a.m.→凌晨五点
en 5 in the morning→早上五点
en 7 o'clock→七点
en quarter past seven→七点一刻
en quarter to seven→六点四十五
en ten to five→五点差十分
en 90 minutes→一个半小时
en an hour→一小时
en a day→一天
en 24 hours→24小时
en 24 hours a day→一天24小时
en 7 days a week→一周七天
en once a week→每周一次
en twice a day→一天两次
en 1v1→1v1
en 1v1 me→来单挑
en 5v5→5v5
en 50/50→五五开
en half price→半价
en double damage→双倍伤害
en 2x damage→两倍伤害
en triple kill→三杀
en 6 feet tall→六英尺高
en six feet→1米8
en 5 miles→五英里
en 5 miles→8公里
en 20 degrees→20度
en minus 10 degrees→零下10度
en -5→负五
en 3.14→3.14
en pi is 3.14→圆周率是3.14
en number one→第一
en number 7→7号
en No. 7→7号
en player two→二号玩家
en part 2→第二部分
en season 3→第三季
en Season 3 episode 5→第三季第五集
en S3E5→第三季第五集
en World War II→二战
en World War II→第二次世界大战
en two thirds→三分之二
en 2/3→三分之二
en one third→三分之一
en ten times→十次
en ten times better→好十倍
en five hundred→五百
en one hundred and twenty→一百二十
en twenty twenty-five→2025年
en 2.5 billion dollars→25亿美元
en $2.5 billion→25亿美元
en $1.99→1.99美元
en £50→50英镑
en a hundred bucks→一百块
en a penny→一分钱
en one more→再来一个
en one last time→最后一次
en the last one→最后一个
en the first one→第一个
en this one→这个
en three or four→三四个
en between 5 and 10→5到10之间
en from 9 to 5→朝九晚五
en nine to five→朝九晚五
en I have two kids→我有两个孩子
en both of us→我们俩
en we're a team of five→我们是五人团队
en I got 3 kills→我拿了三个人头
en GG→GG
en two birds one stone→一石二鸟
en one step at a time→一步一步来
en on second thought→转念一想
en second to none→首屈一指
en in a second→马上
en for one thing→首先
en once upon a time→从前
'''

def rows(table):
    for line in table.strip().splitlines():
        head, texts = line.split(' ', 1)
        source, _, target = head.partition(':')
        yield (source, target or 'zh', *texts.split('→'))


def _name(row):
    return f'{row[0]}-{row[1]} {row[2]} {row[3]}'


def _traditional(text):
    from twobyteasr.subtitle_rules.chinese_script import convert_text
    return convert_text(text, 'zh-Hant')


@pytest.mark.parametrize('source, target, text, output', list(rows(EQUAL)), ids=[_name(row) for row in rows(EQUAL)])
def test_the_same_amount(source, target, text, output):
    for wanted in {output, _traditional(output)}:
        assert compare(text, wanted, source, target).status == SAME
        long = ('こんなに長い前置きがある字幕でも読み違えないかどうか、', '就算是前面有这么长一段话的字幕也不会读错地方，')
        for before, after in (('ねえ、', '那个，'), long) if source == 'ja' else (('well, ', '那么，'), ('even in a caption with such a long opening, ', long[1])):
            assert compare(before + text + '。', after + wanted + '。', source, target).status == SAME
    assert compare(output, text, target, source).status != CHANGED             # the other way round


@pytest.mark.parametrize('source, target, text, output', list(rows(NEVER)), ids=[_name(row) for row in rows(NEVER)])
def test_another_amount(source, target, text, output):
    for wanted in {output, _traditional(output)}:
        verdict = compare(text, wanted, source, target)
        assert verdict.status == CHANGED and set(verdict.detail) == {'source', 'output', 'why'}
        for before, after in (('ねえ、', '那个，'), ('こんなに長い前置きがある字幕でも読み違えないかどうか、', '就算是前面有这么长一段话的字幕也不会读错地方，')):
            assert compare(before + text + '。', after + wanted + '。', source, target).status == CHANGED
    assert compare(output, text, target, source).status == CHANGED


# Found by a second reader, 2026-12-24: right captions the first version refused, and wrong ones it wrote without a word.
REVIEWED = '''
ja HPが3割切った→血量低于三成了
ja HPが3割を切った→血量低于三成了快跑
ja もう3割だ→已经三成了
ja 残り2割→只剩两成了
ja 勝率7割になった→胜率到七成了
ja 5割超えた→超过五成了
ja 残り1割切ってる→只剩不到一成了
ja 15分後→一刻钟后
ja 8時5分前に着いた→七点五十五分到的
ja 8時5分前に着いた→差五分八点到的
ja 8時5分前→八点零五分之前
ja 8時5分に着いた→八点零五分到的
zh:ja 八点零五分→8時5分
ja 9時の5分前→差五分九点
ja 今日から三連休→从今天开始三天连休
ja 平成元年生まれ→1989年出生
ja 平成12年生まれ→2000年出生
ja 令和元年→2019年
ja 嘘八百→胡说八道
ja 十八番の曲→拿手曲目
ja 1ドル150円→一美元兑150日元
ja 10ドル→10刀
ja 3回切った→砍了三刀
ja 十連で星5が2枚→十连出了两张五星
ja 星を5つ集めた→收集了5颗星
ja 2勝1敗→两胜一负
ja 2勝1敗→赢两场输一场
ja 3勝した→赢了三次
ja バージョン1.10→1.10版本
ja バージョン2.0→版本2
ja 10個以下→不超过十个
ja 中3です→我初三
en quarter to nine→差一刻九点
en I lost 20 pounds→我瘦了20磅
en I lost 20 pounds→我瘦了9公斤
en it weighs 5 pounds→重五磅
en a 10 pound bag→10磅的袋子
en it cost me 50 pounds→花了我50英镑
en 100 pounds→一百磅
en fifty k subs→五万订阅
en five grand→五千美元
en that's ten grand→那可是一万美元
en five grand prizes→五个大奖
en 20 bucks→20刀
en you're one in a million→你是万里挑一的
en thanks a million→太感谢了
en 7th grade→初一
en 10th grade→高一
en no less than 10→至少十个
en no more than 10→不超过十个
en three wins two losses→三胜两负
en a five k run→五公里跑
ja 5人以上じゃないと入れない→不到五个人进不去
ja 18歳以上のみ→未满18岁禁止入内
zh:ja 一刻钟→15分
zh:ja 差一刻九点→8時45分
zh:en 一刻钟→15 minutes
zh:en 三刻钟→45 minutes
zh:en 三分之一→33%
zh:ja 老三成了冠军→三男が優勝した
zh:ko 打八折→20% 할인
'''
REVIEWED_WRONG = '''
ja 十連で星5が2枚→十连出了五张二星
ja 2勝1敗→一胜两负
ja 2勝1敗→两负一胜
ja バージョン1.10→1.1版本
ja 8時5分前→七点五十
ja 三連休→两天连休
ja 平成元年→1988年
ja もう3割だ→已经四成了
ja 10ドル→20刀
ja あと1ミリ→就差一米
en three wins two losses→两胜三负
en v1.10→1.1版本
en it weighs 5 pounds→重五英镑
en fifty k subs→五十个订阅
en five grand→五美元
en 7th grade→初二
en one in a million→万分之一
en I've told you a million times→我跟你说过三遍了
zh:en 一刻钟→30 minutes
zh:en 三分之一→30%
zh:ko 打八折→80% 할인
'''
REVIEWED_UNSURE = '''
ja 10個以下→超过十个
ja あと1ミリで倒せた→就差一点点就能打倒
ja 100回言った→说了无数遍了
en less than 10→超过十个
en at least 10→最多十个
en I lost 20 pounds→我瘦了20英镑
en I've told you a million times→我跟你说过无数遍了
zh:en 两三天→a couple of days
'''


@pytest.mark.parametrize('table, wanted', [(REVIEWED, SAME), (REVIEWED_WRONG, CHANGED), (REVIEWED_UNSURE, UNSURE)], ids=['right', 'wrong', 'unsure'])
def test_what_the_second_reader_found(table, wanted):
    found = [(text, output, compare(text, output, source, target)) for source, target, text, output in rows(table)]
    assert not [(text, output, verdict.detail) for text, output, verdict in found if verdict.status != wanted]


def _wrong(table, allowed):
    found = [(*row, compare(row[2], row[3], row[0], row[1])) for row in rows(table)]
    return [f'{row[0]}:{row[1]} {row[2]} → {row[3]}: {row[4].status} {row[4].detail}' for row in found if row[4].status not in allowed]


def test_caption_wording():
    assert _wrong(IN_SENTENCES, {SAME}) == []
    assert _wrong(WRONG, {CHANGED}) == []


def test_words_with_a_numeral_in_them_are_no_amounts():
    assert _wrong(WORDS, {SAME, UNSURE}) == []
    assert len(_wrong(WORDS, {SAME})) <= 8                                      # idioms that leave the number out


@pytest.mark.parametrize('text, output, language, wanted', [
    ('午後3時に集合', '凌晨3点集合', 'ja', {'source': '午後3時', 'output': '凌晨3点', 'why': 'differs'}),
    ('12月に発売', '12日发售', 'ja', {'source': '12月', 'output': '12日', 'why': 'unit'}),
    ('100億もらった', '拿到了很多钱', 'ja', {'source': '100億', 'output': '', 'why': 'missing'}),
    ('これください', '请给我100日元', 'ja', {'source': '', 'output': '100日元', 'why': 'added'}),
    ('Aは3個、Bは5個', 'A有5个、B有3个', 'ja', {'source': '3 … 5', 'output': '5 … 3', 'why': 'moved'}),
])
def test_the_difference_names_both_amounts(text, output, language, wanted):
    assert number_detail(text, output, 'zh-Hans', language) == wanted
    assert validate_translation(text, output, 'zh-Hans', language) == 'number_mismatch'


@pytest.mark.parametrize('text, output, source, target', [
    ('3人で行こう', '我们一起去吧', 'ja', 'zh'),                                    # a small plain number, left out
    ('Tre ore', '三个小时', 'it', 'zh'), ('Ho 3 amici', '我有几个朋友', 'it', 'zh'),    # no reader of that language's words
])
def test_what_cannot_be_judged_is_unsure_and_no_refusal(text, output, source, target):
    assert compare(text, output, source, target).status in (SAME, UNSURE)
    assert validate_translation(text, output, 'zh-Hans', source) is None


@pytest.mark.parametrize('text, output, source, target', [
    ('Ho 3 amici', '我有5个朋友', 'it', 'zh-Hans'), ('Das kostet 100 €', '这个要10欧元', 'de', 'zh-Hans'), ('Il est 15 h', '现在是下午四点', 'fr', 'zh-Hans'),
    ('我有3个朋友', 'Tengo 5 amigos', 'zh', 'es'), ('打八折', 'desconto de 80%', 'zh', 'pt'), ('50%的人', '15 % людей', 'zh', 'ru'),
])
def test_a_contradicting_digit_is_changed_in_every_direction(text, output, source, target):
    assert validate_translation(text, output, target, source) == 'number_mismatch'


def test_a_library_name_with_a_number_in_it_is_no_amount():
    terms = [dict(source='スタジオ54', target='54号工作室', aliases=[], target_aliases=['Studio 54'])]
    assert check_numbers('スタジオ54に3人来た', '有3个人来了Studio 54', 'zh-Hans', 'ja', terms=terms).status == SAME
    assert check_numbers('スタジオ54に3人来た', '有4个人来了Studio 54', 'zh-Hans', 'ja', terms=terms).status == CHANGED


def test_what_a_request_is_told_about_the_amounts():
    assert stated('100億円を3人で', 'ja') == [{'kind': 'currency:JPY', 'value': '10000000000', 'count': 1}, {'kind': 'number', 'value': '3', 'count': 1}]
    assert stated('もう一回、一緒に', 'ja') == [] and stated('午後3時', 'ja') == [{'kind': 'time_of_day', 'value': '15:00', 'count': 1}]
    assert only_amounts('2026年12月23日。', 'ja') and only_amounts('100%', 'zh') and not only_amounts('12月だ', 'ja')


def test_odd_input_is_no_crash_and_stays_quick():
    draw, pieces = random.Random(28), list('0123456789０９²½,.:/~-+％%点分時半年月日人個百千万億兆两〇零壱第もうの几数,、 $¥円') + ['hour', 'half ', 'ひとり', '세 ', '번', 'out of ', '\n', '⟦F1⟧']
    started = time.perf_counter()
    for _ in range(3000):
        text = ''.join(draw.choices(pieces, k=draw.randint(1, 14)))
        for language in ('ja', 'zh', 'en', 'ko'):
            assert compare(text, text, language, language).status == SAME, (language, text)
    compare('1234567 ' * 400, '七百万个' * 400, 'ja', 'zh')
    assert time.perf_counter() - started < 8


# -- the generator ------------------------------------------------------------------------------------------------

UNITS = '〇一二三四五六七八九'
KOREAN = {'個': (*'한 두 세 네 다섯 여섯 일곱 여덟 아홉 열'.split(),)}


def _han(number, language):
    """123 as it is said: 一百二十三, 百二十三, 백이십삼."""
    digits = '영일이삼사오육칠팔구' if language == 'ko' else UNITS.replace('〇', '零')
    steps = '천백십' if language == 'ko' else '千百十'
    if number >= 10_000:
        high, low = divmod(number, 10_000)
        head = '' if language == 'ko' and high == 1 else _han(high, language)
        gap = '零' if language == 'zh' and 0 < low < 1000 else ''
        return head + ('만' if language == 'ko' else '万') + gap + (_han(low, language) if low else '')
    if not number:
        return digits[0]
    text, gap = '', False
    for size, step in zip((1000, 100, 10, 1), (*steps, '')):
        digit, number = divmod(number, size)
        if not digit:
            gap = bool(text)
            continue
        if gap and language == 'zh':
            text += '零'
        gap = False
        single = digit == 1 and step and (language != 'zh' or step == '十' and not text)
        text += ('' if single else digits[digit]) + step
    return text


SMALL = ('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen').split()
TENS = 'twenty thirty forty fifty sixty seventy eighty ninety'.split()


def _word(number, language):
    if language != 'en':
        return _han(number, language)
    if number < 20:
        return SMALL[number]
    if number < 100:
        return TENS[number // 10 - 2] + (f'-{SMALL[number % 10]}' if number % 10 else '')
    if number < 1000:
        return SMALL[number // 100] + ' hundred' + (f' and {_word(number % 100, "en")}' if number % 100 else '')
    return _word(number // 1000, 'en') + ' thousand' + (f' {_word(number % 1000, "en")}' if number % 1000 else '')


def _wide(text):
    return ''.join(chr(ord(char) + 0xfee0) if char.isdigit() else char for char in text)


def _decimal(value: Fraction):
    return f'{float(value):.6f}'.rstrip('0').rstrip('.')


def _number(value, language):
    """Every way to write one number."""
    value = Fraction(value)
    if value.denominator != 1:
        return [_decimal(value)]
    number = int(value)
    found = [str(number)]
    if language in ('ja', 'zh'):
        found.append(_wide(str(number)))
    if number >= 1000:
        found.append(f'{number:,}')
    if number < 100_000:
        found.append(_word(number, language))
    scales = {'en': ((10**9, ' billion'), (10**6, ' million')), 'ko': ((10**8, '억'), (10**4, '만'))}.get(language, ((10**8, '億' if language == 'ja' else '亿'), (10**4, '万')))
    for size, name in scales:
        if number >= size and number % (size // 1000) == 0:
            found.append(_decimal(Fraction(number, size)) + name)
    if language in ('ja', 'zh') and number >= 10_000 and number % 10_000 and number < 10**8:
        found.append(f'{number // 10_000}万{number % 10_000}' if number % 10_000 >= 1000 else str(number))
    return found


def _hour(minute, language):
    """A time of day: 24 hours, and 12 hours with the word that tells which half."""
    hour, rest = divmod(minute, 60)
    small, late = (hour - 1) % 12 + 1, hour >= 12
    if language == 'en':
        tail = ' pm' if late else ' am'
        return [f'{hour:02d}:{rest:02d}', f'{small}:{rest:02d}{tail}'] + ([f'{small}{tail}'] if not rest else [])
    mark = {'ja': '時', 'zh': '点', 'ko': '시'}[language]
    halves = {'ja': ('午前', '午後'), 'ko': ('오전 ', '오후 '), 'zh': ('凌晨' if hour < 5 else '上午', '晚上' if hour >= 19 else '下午')}[language]
    minutes = [''] if not rest else [f'{rest}' + {'ja': '分', 'zh': '分', 'ko': '분'}[language]] + (['半' if language != 'ko' else '반'] if rest == 30 else [])
    gap = ' ' if language == 'ko' else ''
    return [f'{hour:02d}:{rest:02d}'] + [f'{head}{mark}{gap if tail else ""}{tail}' for tail in minutes
                                          for head in (str(hour), halves[late] + str(small), halves[late] + (_word(small, language) if language != 'ko' else str(small)))]


def _length(minutes, language):
    hours, rest = divmod(minutes, 60)
    hour, minute, half = {'ja': ('時間', '分', '時間半'), 'zh': ('个小时', '分钟', '个半小时'), 'ko': ('시간', '분', '시간 반'), 'en': (' hours', ' minutes', ' and a half hours')}[language]
    found = [f'{minutes}{minute}']
    if hours:
        joined = {'zh': f'{hours}小时{rest}分钟', 'en': f'{hours} hour{"s" * (hours > 1)} and {rest} minutes', 'ko': f'{hours}시간 {rest}분', 'ja': f'{hours}時間{rest}分'}[language]
        found.append(joined if rest else f'{hours}{hour}' if hours > 1 or language != 'en' else 'an hour')
        if rest == 30:
            found.append(f'{hours}{half}' if hours > 1 or language != 'en' else 'an hour and a half')
            if language == 'zh':
                found.append(('两' if hours == 2 else _han(hours, 'zh')) + half)
    elif rest == 30:
        found.append({'ja': '30分間', 'zh': '半小时', 'ko': '30분', 'en': 'half an hour'}[language])
    return found


MONTHS = 'January February March April May June July August September October November December'.split()
THINGS = {'people': dict(ja='{}人', zh='{}个人', en='{} people', ko='{}명'), 'times': dict(ja='{}回', zh='{}次', en='{} times', ko='{}번'),
          'years old': dict(ja='{}歳', zh='{}岁', en='{} years old', ko='{}살'), 'points': dict(ja='{}点', zh='{}分', en='{} points', ko='{}점')}
MONEY = {'JPY': dict(ja='{}円', zh='{}日元', en='{} yen', ko='{}엔'), 'USD': dict(ja='{}ドル', zh='{}美元', en='${}', ko='{}달러'),
         'CNY': dict(ja='{}人民元', zh='{}人民币', en='{} yuan', ko='{}위안')}


def _say(meaning, language):
    """All the ways this language writes the meaning."""
    kind, *value = meaning
    if kind == 'count':
        number, thing = value
        numbers = _number(number, language) if language != 'ko' else [str(number)]
        if language == 'zh' and number == 2:
            numbers = ['2', '两']
        return [THINGS[thing][language].format(text) for text in numbers]
    if kind == 'money':
        amounts = [text for text in _number(value[0], language) if value[1] != 'USD' or language != 'en' or text[0].isdigit()]
        return [MONEY[value[1]][language].format(text) for text in amounts]
    if kind == 'number':
        return _number(value[0], language)
    if kind == 'negative':
        return [{'ja': 'マイナス{}度', 'zh': '零下{}度', 'en': 'minus {} degrees', 'ko': '영하 {}도'}[language].format(value[0]), f'-{value[0]}' + {'ja': '度', 'zh': '度', 'en': ' degrees', 'ko': '도'}[language]]
    if kind == 'degrees':
        return [f'{value[0]}' + {'ja': '度', 'zh': '度', 'en': ' degrees', 'ko': '도'}[language]]
    if kind == 'share':
        found = [f'{_decimal(value[0])}%', f'{_decimal(value[0])}％'] + ([f'百分之{_han(int(value[0]), "zh")}'] if language == 'zh' and value[0].denominator == 1 and value[0] < 100 else [])
        if value[0].denominator == 1 and value[0] % 10 == 0 and 0 < value[0] < 100 and language in ('ja', 'zh'):
            found.append(f'{int(value[0]) // 10}割' if language == 'ja' else _han(int(value[0]) // 10, 'zh') + '成')
        return found
    if kind == 'part':
        top, bottom = value
        return [{'ja': f'{bottom}分の{top}', 'zh': f'{_han(bottom, "zh")}分之{_han(top, "zh")}', 'ko': f'{bottom}분의 {top}', 'en': f'{top}/{bottom}'}[language]]
    if kind == 'range':
        low, high = value
        return [THINGS['people'][language].format(f'{low}{mark}{high}') for mark in {'ja': '~〜-', 'zh': '~到至', 'ko': '~', 'en': ('-', ' to ')}[language]]
    if kind == 'ordinal':
        number = value[0]
        tail = 'th' if 10 < number < 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(number % 10, 'th')
        return {'ja': [f'{number}回目', f'第{number}回'], 'zh': [f'第{number}次', f'第{_han(number, "zh")}次'], 'en': [f'the {number}{tail} time'], 'ko': [f'{number}번째']}[language]
    if kind == 'month':
        return {'ja': [f'{value[0]}月', f'{_wide(str(value[0]))}月'], 'zh': [f'{value[0]}月', f'{_han(value[0], "zh")}月'], 'en': [MONTHS[value[0] - 1]], 'ko': [f'{value[0]}월']}[language]
    if kind == 'day':
        return {'ja': [f'{value[0]}日'], 'zh': [f'{value[0]}日', f'{_han(value[0], "zh")}日', f'{value[0]}号'], 'en': [f'the {value[0]}th'], 'ko': [f'{value[0]}일']}[language]
    if kind == 'date':
        year, month, day = value
        return {'ja': [f'{year}年{month}月{day}日', f'{year}/{month}/{day}'], 'zh': [f'{year}年{month}月{day}日', f'{year}年{_han(month, "zh")}月{_han(day, "zh")}日'],
                'en': [f'{MONTHS[month - 1]} {day}, {year}', f'{day} {MONTHS[month - 1]} {year}'], 'ko': [f'{year}년 {month}월 {day}일']}[language]
    if kind in ('clock', 'time of day'):
        # 3点 on its own is both 3:00 and 15:00; the other half of the day is only wrong when the text says which one it means.
        return [text for text in _hour(value[0], language) if kind == 'clock' or value[0] >= 780 and not text.startswith('12') or not text.startswith(('1', '2', '3', '4', '5', '6', '7', '8', '9')) or text.endswith('m')]
    if kind == 'length':
        return _length(value[0], language)
    if kind == 'days':
        return [{'ja': f'{value[0]}日間', 'zh': f'{value[0]}天', 'en': f'{value[0]} days', 'ko': f'{value[0]}일 동안'}[language]]
    if kind == 'pair':
        one, two, which = value
        return [[{'ja': f'りんごは{one}個、みかんは{two}個', 'zh': f'苹果{one}个，橘子{two}个', 'en': f'{one} apples and {two} oranges', 'ko': f'사과 {one}개, 귤 {two}개'}[language],
                {'ja': f'Aが{one}点でBが{two}点', 'zh': f'A得了{one}分，B得了{two}分', 'en': f'A got {one} points and B got {two} points', 'ko': f'A는 {one}점, B는 {two}점'}[language]][which]]
    raise ValueError(kind)


def _other_digit(draw, number, low=1):
    """Another number that looks alike: one digit, a zero more or less, or a neighbour."""
    text = str(number)
    while True:
        at = draw.randrange(len(text))
        found = int(draw.choice([text[:at] + draw.choice('0123456789') + text[at + 1:], text + '0', text[:-1] or '0', str(number + 1)]))
        if found != number and found >= low:
            return found


def _draw(draw):
    """A meaning, and another one that must never pass for it."""
    kind = draw.choice('count count money money number large share part range ordinal month day date clock clock length length days negative decimal pair'.split())
    if kind == 'count':
        number, thing = draw.randint(3, 999), draw.choice(list(THINGS))
        return (kind, number, thing), (kind, _other_digit(draw, number, 3), thing)
    if kind == 'money':
        number, unit = draw.choice([draw.randint(3, 9999), draw.randint(1, 999) * 1000, draw.randint(1, 99) * 10**7]), draw.choice(list(MONEY))
        return (kind, number, unit), (kind, number, draw.choice([other for other in MONEY if other != unit])) if draw.random() < .4 else (kind, _other_digit(draw, number, 3), unit)
    if kind == 'number':
        number = draw.randint(11, 99_999)
        return (kind, number), (kind, _other_digit(draw, number, 11))
    if kind == 'large':
        number = draw.randint(1, 999) * 10 ** draw.randint(4, 9)
        return ('number', number), ('number', number * 10 if draw.random() < .5 else number // 10)
    if kind == 'decimal':
        value = Fraction(draw.randint(1, 99) * 10 + draw.randint(1, 9), 10)
        return ('number', value), ('number', value * 10 if draw.random() < .5 else value + 1)
    if kind == 'share':
        value = Fraction(draw.choice([draw.randint(1, 99) * 10, draw.randint(1, 999)]), 10)
        return (kind, value), draw.choice([(kind, value * 10), (kind, value + 1)])
    if kind == 'part':
        bottom = draw.randint(3, 9)
        top = draw.choice([top for top in range(1, bottom) if Fraction(top, bottom).denominator == bottom])
        return (kind, top, bottom), draw.choice([(kind, top, bottom + 1), ('count', bottom, 'points')])
    if kind == 'range':
        low = draw.randint(3, 40)
        high = low + draw.randint(1, 9)
        return (kind, low, high), draw.choice([(kind, low, high + 1), (kind, low + 1, high + 2), ('count', int(f'{low}{high}'), 'people'), ('count', high, 'people')])
    if kind == 'ordinal':
        number = draw.randint(2, 30)
        return (kind, number), (kind, number % 30 + 2 if number % 30 + 2 != number else number + 1)
    if kind == 'month':
        month = draw.randint(1, 12)
        return (kind, month), draw.choice([(kind, month % 12 + 1), ('day', month) if month > 3 else (kind, month % 12 + 1)])
    if kind == 'day':
        day = draw.randint(4, 20)
        return (kind, day), (kind, day + draw.choice([-1, 1]) if day > 4 else 5)
    if kind == 'date':
        year, month, day = draw.randint(1990, 2030), draw.randint(1, 12), draw.randint(1, 28)
        return (kind, year, month, day), draw.choice([(kind, year - 1, month, day), (kind, year, month % 12 + 1, day), (kind, year, month, day % 28 + 1)])
    if kind == 'clock':
        minute = draw.randint(1, 23) * 60 + draw.choice([0, 0, 0, 30, 15, 40])
        if draw.random() < .5 and minute // 60 != 12:
            return ('time of day', minute), ('time of day', (minute + 720) % 1440)
        return (kind, minute), (kind, (minute + 60) % 1440)
    if kind == 'length':
        minutes = draw.choice([30, 90, 150, draw.randint(3, 59), draw.randint(61, 400)])
        return (kind, minutes), draw.choice([(kind, minutes + 5), (kind, minutes * 60)])
    if kind == 'days':
        number = draw.randint(3, 60)
        return (kind, number), draw.choice([(kind, number + 1), ('length', number * 60)])
    if kind == 'negative':
        number = draw.randint(2, 40)
        return (kind, number), draw.choice([(kind, number + 1), ('degrees', number)])
    one = draw.randint(3, 40)
    two = one + draw.randint(1, 20)
    which = draw.randrange(2)
    return (kind, one, two, which), (kind, two, one, which)


FRAMES = {'ja': ('{}', '{}です', 'たぶん{}だと思う', 'えっと、{}ですね。', '本当に{}？'), 'zh': ('{}', '是{}', '我觉得大概是{}吧', '呃，{}呢。', '真的是{}？'),
          'en': ('{}', "it's {}", 'I think it was {}', 'well, {}.', 'really {}?'), 'ko': ('{}', '{}입니다', '아마 {}인 것 같아', '음, {}이네요.', '정말 {}?')}
DIRECTIONS = [('ja', 'zh')] * 4 + [('en', 'zh'), ('ko', 'zh'), ('zh', 'ja'), ('zh', 'en'), ('zh', 'ko'), ('ja', 'en'), ('ja', 'ko'), ('en', 'ja')]


def test_random_amounts_in_every_way_of_writing_them(capsys):
    draw, tally, refused, missed = random.Random(20261223), Counter(), [], []
    started = time.perf_counter()
    for number in range(6000):
        source, target = draw.choice(DIRECTIONS)
        meaning, another = _draw(draw)
        equal, frame = number % 2 == 0, draw.randrange(5)
        text = FRAMES[source][frame].format(draw.choice(_say(meaning, source)))
        output = FRAMES[target][frame].format(draw.choice(_say(meaning if equal else another, target)))
        if target == 'zh' and draw.random() < .3:
            output = _traditional(output)
        verdict = compare(text, output, source, target)
        tally[equal, verdict.status] += 1
        if equal and verdict.status == CHANGED:
            refused.append((meaning, source, text, target, output, verdict.detail))
        elif not equal and verdict.status == SAME:
            missed.append((meaning, another, source, text, target, output))
    took = time.perf_counter() - started
    with capsys.disabled():
        print(f'\n6000 pairs in {took:.1f} s. Equal {sum(tally[True, s] for s in (SAME, UNSURE, CHANGED))}: {tally[True, SAME]} same, {tally[True, UNSURE]} unsure, {tally[True, CHANGED]} refused. '
              f'Wrong {sum(tally[False, s] for s in (SAME, UNSURE, CHANGED))}: {tally[False, CHANGED]} refused, {tally[False, UNSURE]} unsure, {tally[False, SAME]} missed.')
    assert refused == [] and missed == []
    assert tally[True, SAME] >= .995 * 3000 and tally[False, CHANGED] >= .98 * 3000 and took < 10
