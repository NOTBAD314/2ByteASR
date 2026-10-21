# Windows 隔离验收准备

本页复现0.5.0内部候选的宿主隔离准备。它不会关闭`TWOBYTEASR_TEST_ROOT`保护，也不写日常工程、模型或AppData。宿主隔离通过与另一台干净Windows通过要分开记录。

在项目根目录使用已有Python3.10主模型环境和已取得的SenseVoice模型：

```powershell
.venv-main\Scripts\python.exe scripts\prepare_windows_qa.py `
  --output tmp\qa-new-candidate `
  --runtime-source .venv-main `
  --model-source models\SenseVoiceSmall
```

输出必须在明确的`tmp`路径内；运行库和模型不覆盖已有目录。脚本只复制现有输入，不下载、升级依赖或复制任何provider配置/密钥。输出的`qa-environment.json`记录复制来源、文件数、字节数、Python身份、必要模型文件、实际依赖导入和完整子进程隔离变量。采用其他模型时，这个准备命令不构成该模型已可推理的证明。

冻结EXE审计控制器应采用该receipt中的`launch_environment`，尤其是`TWOBYTEASR_MAIN_PYTHON`和`2BYTEASR_MODEL_ROOT`，并在同一根目录创建新的媒体、工程及审计配置。仅将工作区`.venv-main`路径传给被隔离的worker会因越界被拒；解决方法是将运行库复制到QA根内，不能移除边界检查。无密钥测试使用全新默认设置并明确关闭全部可选AI步骤，不填写假密钥或不可用provider。

Node/esbuild的fresh bundle需要其正常子进程能够启动。本机sandbox曾返回`EPERM`；宿主控制器获得针对该构建子进程的执行权限后成功。此权限和Windows管理员权限不是一回事；不要为此关闭系统安全策略或让所有测试以管理员运行。

## 短中文样本

使用系统已经安装的简体中文SAPI语音生成内部测试WAV：

```powershell
.\scripts\create_chinese_qa_sample.ps1 -OutputDirectory tmp\qa-new-chinese-sample
```

没有中文语音时命令明确失败，不自动切到云服务。已有输出不被覆盖。样本文字由本项目为QA新写，Microsoft Huihui离线合成；JSON记录voice token、PCM格式、时长、SHA和`synthetic_speech`身份。这是一段有明确来源、无私人内容的识别输入；最终字幕必须由真实worker生成，不能把参考文字直接注入结果。

本轮实际样本为11.155147秒、22050Hz/16bit/mono。它可以验证中文路径，不代表游戏实况麦克风质量基准或人工听感认证。Qt`QInputMethodEvent`中文提交、实体微软拼音输入以及真人听音各有独立结论。

## 测试VM恢复边界

原测试VM此前Tools心跳及桌面失活。恢复前先检查`vmrun list`、VM日志、宿主内存/磁盘和所选VM绝对路径；运行中的磁盘不能直接复制。VM已关机时，将完整磁盘链、配置及已有快照文件复制到独立目录并核验哈希，可保留已知测试数据而不修改原件。

正常启动/软关机与Tools检查使用短超时；超时只结束控制器请求，不杀VM进程。原VM的加密密码必须由已有授权配置提供，不能猜测、删除TPM或改写加密字段。无法取得密码时，可使用现有获准ISO建立另一空盘可丢弃VM，明确记录ISO/Tools SHA、Windows版本、CPU/内存、是否安装开发工具和是否进行过产品验证。

本轮原VM的23文件、38,642,016,323 bytes离线复制和逐SHA核验成功；其原加密VM保留。独立空盘VM的安装进展和后续产品验收以本轮environment及新候选回执为准，本页不代签VM主流程通过。强断电原VM、删/回滚磁盘或快照、删除运行锁、重启宿主、修改全局虚拟化及购买资源均未包含在这套准备命令中。
