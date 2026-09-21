# ADR 0048：独立封面文档、像素画布与继承式验收隔离

日期：2026-09-21。状态：采用（发布验收跟随封面实施计划）。

封面是静态、离线文档，不能借用视频工程的字幕数据或撤销历史。Studio入口在点击时捕获export_project_snapshot、视频图和工程时间，复用frame_export完整分辨率合成；解码结束立即把PNG字节放入新文档。包含的软件字幕是底图像素，不转换为可编辑文字。

`.2bytecover`采用版本1自包含ZIP：document.json保存稳定图层ID、画布、顺序、可见/锁定、变换、文字/样式及来源时间；assets/下以SHA256寻址原始图片字节。无临时路径依赖，不提取外部路径。加载未知版本/非法结构保留当前文档；单张素材缺失保留其他图层并允许重新定位。保存使用同目录临时文件、flush/fsync和os.replace；图片用QSaveFile。任何失败保留原件与未保存状态。

文档使用画布像素坐标，QGraphicsView只改变展示映射。共享CoverRenderer为画布提供原图/文字栅格，为导出快照提供相同内容；棋盘/选框/控制点仅由视口绘制。Qt原生QPlainTextEdit负责中文IME/选择/换行，图层与样式保留结构化信息。QUndoStack仅属于封面会话，手势一条命令；背景IO只访问独立快照和QImage，不操作GUI场景。

测试在最早twobyteasr包导入时根据显式TWOBYTEASR_TEST_ROOT重定向环境与QSettings，源启动器、冻结EXE和Windows spawn共享绝对隔离根；org/application保持独立INI命名空间，禁用旧配置迁移。普通用户启动不激活隔离。验证前后逐项比较相关注册表真实值/位置和现存配置白名单，不输出密钥、不以缺失文件作为保护证据。

参考Qt 6.9实际安装接口：[QGraphicsScene::render](https://doc.qt.io/qt-6.9/qgraphicsscene.html#render)、[QUndoStack](https://doc.qt.io/qt-6.9/qundostack.html)、QSaveFile。已核对本机PySide6/Qt6.9.2与官方场景分层、命令合并/clean-state说明。导出选用共享QImage绘制而非场景抓屏，避免视口/DPI/选择状态进入结果。
