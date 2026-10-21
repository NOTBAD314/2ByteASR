# 2026-10-02 macOS production worker runtime

## Goal
Fix SenseVoice production worker environment identity in native 0.5.0; build a new private arm64 app, verify moved Unicode launch, cold GUI preparation, Chinese Home recognition, Studio exports and restart reuse.

## Non-goals
No Docker, Windows Setup rebuild, cloud AI, model/hardware matrix, public release, visibility or main changes. Preserve all old packages and private inputs. Earlier fixed authorizations remain historical. The latest direct authorization permits sequential new standard 60-minute native runs until verified success or10USD actual additional billing. Stop when acceptance passes; investigate and repair specific failures between runs.

## Acceptance criteria
- Real venv subprocess regression distinguishes entry path, resolved base and two environments sharing one base; registry persistence/cache/Unicode/missing cases.
- Installation, registration, probe and actual worker use the same venv entry; full stdlib identity before FunASR import, allowlisted environment evidence, complete import traceback.
- Frozen child and external Python routes remain distinct; no global environment mutation or path-boundary weakening.
- Exact source/workflow SHAs; fixed official Node24 Actions; fresh compute/storage checks and observed billing under the explicitly authorized 10 USD cap before each dispatch.
- Archive real .app before optional acceptance; preserve receipts first; download and verify new private artifacts independently.
- Build, moved startup, cold model, Home, Studio and restart reuse statuses reflect observed native behavior.
- HANDOFF records remote objects and limited public C delta; Windows affected regressions pass.

## Current state

Current continuation run3 passed strict native acceptance:36975908980/attempt1/workflow=source cfe9b13d. Media/app/Unicode moved minimal-PATH startup/cold GUI SenseVoice/actual no-key Chinese Home/Studio four real composed frames/edit two cuts undo-redo save-reopen/four GUI subtitles/parser/12s captioned AV complete decode/new-media restart inference unchanged runtime-model all passed. Stop additional dispatches. Native89pass2platformskip; root/exact frozen90pass1skip. Final real app485597331bytes/SHA643070ba...36b94 is archived and downloaded; official digest/member SHA/size/inner CRC verified. All3realapps and receipts preserved. LimitedC2480payload/2483members sealed,8changed0added0removed,139links/scope/CRC/memberSHA passed. Historical five-run and two-run results below are immutable and superseded only in current authorization/status.

## Tasks
1. Reproduce registry venv entry failure cheaply and repair selection, diagnostics and readiness transaction.
2. Add restart reuse audit and preserve bounded receipts; verify local shared Windows paths.
3. Review official fixed Node24 Action revisions; freeze complete private source in independent clone.
4. Fresh billing/storage preflight, append private branch, dispatch first new run, retrieve exact results.
5. Only if necessary, fix a specific first-run failure and dispatch one second new run after fresh checks.
6. Preserve artifacts and private source bundle; update HANDOFF, project state, packaging documentation and permitted C.

## Verification strategy
Real temporary environments and production subprocess helper first, targeted per-file offscreen Windows tests next, early POSIX regression on macOS before expensive dependencies, then real moved frozen app GUI and second launch using unchanged profile/runtime/models.

## Decisions
Keep symlink entry for execution and canonical target for boundary/provenance only. Existing main and original checkout index remain unchanged; isolated private clone for remote append.

## Findings
resolve_runtime_python currently calls candidate.resolve(), losing POSIX venv identity. Worker imports FunASR before any diagnostic and truncates traceback to error text. No native cause claim yet.

## Progress
- Attachment authorization and exact baseline read; relevant code reviewed.

## Blockers

None. Required native CPU acceptance and local artifact/public-C sealing all passed. All three applications/receipts are independently verified and handed off. Latest direct until-success-or-10USD authorization supersedes old fixed-slot limits; success reached, so no further CI.

## Additional authorization and Studio follow-up (04:25 UTC)

- User explicitly authorized five further CI retries and up to 10 USD for testing. Fresh authenticated billing shows repository Actions budget 10 USD, spent 0, StopYes; account Actions budget remains 0/StopYes. Included minutes 744/2000, gross 4.47 USD fully discounted. Paid allowance is a budget, not evidence of prepaid balance. Preserve other budgets and verify available compute before each dispatch.
- First retain readiness profile/stage, real audio telemetry/player/render state, failure screenshot, scoped Studio/audio logs and original owned QA project. No assumed audio/cache root cause. Next runs must retain real application even on later failure.
- Strengthen restart with distinct owned media so the second actual Start requires fresh model inference while retaining unchanged runtime/model files. No cloud AI.
- Use independent tmp/macos-studio-20261002 work directories and releases/0.5.0-macos-studio-20261002-r5 for new evidence; do not rewrite r4 receipts or C.

- Cheap Windows real interpreter regression: first 5 passed; POSIX symlink branch is explicitly not yet executed. Native early stage will exercise it. Package version lookup made lazy so stdlib-only registry/diagnostics can run before requests exists. External Python cleans only child environment, retains canonical safety boundaries.

- Shared Windows/Mac targeted suite: 109 passed / 1 skipped, cloud calls 0. Added sixth transaction regression: readiness child may select candidate but cannot replace old registration. Fresh billing read 382.3/2000 included minutes, $0 billable, $0 Actions budget StopYes; 12 live artifacts / 2,397,923,462 bytes with one-day app retention. New upload bound 600 MiB incl receipts.

- Frozen-source Windows suite found two fixture-only failures (omitted Windows launcher source and developer venv configuration), with 123 passing / 1 skipped. These two remain covered in original Windows workspace; they are explicitly deselected for the private Mac input. Review also removed duplicated library environment restoration. Final exact source 6252d6c59d85bdda494a3a848de15ce7d1718fe9. Branch tree contains only manual workflow, so old CI suspension is unnecessary.

- Final Windows suite 125 passed / 1 skipped; private Mac input 123 passed / 1 skipped / 2 explicitly deselected Windows fixtures. Two ordinary private appends pushed; main and workflows untouched. Run 36958646030 / attempt 1 accepted at 03:05 UTC, exact workflow/source 6252d6c. Early native POSIX six-test regression passed. Complete private source bundle and 1833 input hashes verified locally; old five packages retained.

- First new run 36958646030 strictly failed after preserving app83e12682…cc3bb. GUI cold preparation reached real ready: installed/returned/registered/production worker all retained the same venv entry; native counterfactual resolved base has funasr_spec null. This proves the resolve mechanism on this exact installation, while old run had no worker identity to prove exclusivity.
- Two later concrete failures: cold audit bypassed ordinary return refresh (selector absent), and production Home inherited subtitle_core SCRIPT_DIR=Contents/MacOS rather than launcher-established Frameworks resource root. Restart actual task failed at missing worker before model import; no Home/Studio success claimed. Second-run repair uses normal Home return, platform-scoped worker root, native FFmpeg suffix, accurate not_executed status and bounded native audit shutdown. No reinstall/weight deletion or hiddenimports workaround.

- Second-run reviewed source ce3f9ff5, first parent6252d6c. 130 passed/1skip original Windows;128 passed/1skip/2explicit Windows fixture exclusions frozen. Fresh $0StopYes billing and14 live objects recorded; reserve whole first600min for billing display lag. No main/workflow registration change needed.

- Second and last authorized run36960889684/attempt1 accepted03:35UTC atce3f9ff5. Private bundle1833 source entries verified; oldfive andfirstnewapp/receipts remain. No automatic thirdrun regardless result.

## Final native milestone

- Second run36960889684/attempt1 completed with strict failure. App/media/architecture/linkage/ad hoc signature/Unicode relocation/direct and LaunchServices minimal-PATH startup passed. GUI cold SenseVoice actual model ready passed.
- Actual Home clicked Start, launched external worker43964 using registered venv entry, imported FunASR1.4.1 and performed inference (load17.317s/inference2.987s); returned nonempty original Chinese, saved four-cue project. No injected transcript or cloud AI. Studio entry readiness wait90s failed; specific failing readiness substage is not preserved. Editing/cut/undo/redo/save-reopen and four GUI subtitle/video exports are not executed.
- Independent normal-exit/restart sameprofile second actual Start completes using ASR cache. Exact registration plus runtime/model size/SHA/mtime snapshots identical, no runtime override or redownload. This is cache reuse, not another fresh external model inference; audit's high-level worker-start check cannot substitute for ASR model process evidence.
- Latest native suite72passed/2platformskip, early six actual POSIX tests passed. Shared Windows130passed/1skip, accurate frozen128passed/1skip/2explicit Windows fixture exclusions; cloud0.
- Account fresh final observation744/2000included min, gross4.47USD minus discount4.47USD -> billable0, zero Actions budget/StopYes, storage rounded0/0.5GB(7%). Main fbc02c51/private branchce3f9ff5, allthree workflowsactive; original developerHEAD/index unchanged.
- Full user acceptance remains incomplete because Studio/exports failed or unexecuted. Keep this plan active for evidence-led follow-up; do not close the product goal or start a third native run.

## Acceptance review

Met: small real interpreter regression; same-entry install/registration/probe/Home identity; preserved safety/frozen routing; exact reviewed input and Node24 revisions; fresh quota each dispatch; real app archived before optional acceptance; honest independent results; Windows affected tests.
Partial: restart proves sameprofile/cache and unchanged runtime/models, but no second fresh model inference.
Not met: Studio readiness, Chinese edits/cut/undo/redo/save-reopen, four GUI subtitle exports, actual captioned short-video validation. Remaining evidence needs readiness.profile/stage/Studio trace/failure screenshot. This is not yet a root-cause diagnosis.
Local handoff and limited C sealing follow artifact verification; no further native source edits or remote actions planned in this authorization.

- Evidence limitation: inherited SENSEVOICE_PROCESS QWEN_DEVICE/cuda availability metadata is statically hardcoded in asr.py, not measured Mac hardware evidence; CPU native wheel/worker selection and MPS tensor doctor are separate. Recorded for follow-up, not expanded into this bounded repair.

- Preservation limitation: collector did not select generated .2byteproj file. Save success/path and original recognition text/time events remain in Home receipts, but the original QA project cannot be called permanently archived. Future bounded collection should explicitly include the owned QA project, without uploading arbitrary user data/cache.

- Final local handoff sealed: both new apps verified GitHub digest, outer/inner ZIP CRC and selected member SHA/size; latest84files/482744338bytes, actual app472754080bytes/SHA8a88b579...979b8. Limited C2477payload/2480members,139304226bytes/SHA1dd862e9...2e1951,18updated/3added/0removed,139links; oldC unchanged. Exact local review2fb91a84302d534ce00524c269db448346b09f2f checks all2477 raw blobs; native tested source remainsce3f9ff5. HANDOFF/BUILD_VALIDATION/REMOTE_OBJECTS/SOURCE_LINEAGE record strict failure and exact immediate parents.

- Additional run1 accepted 04:32 UTC: run36965034989/attempt1, exact workflow/source4f00e5cd8bafca7ae580228e5e1f17ebf08ee567. Two private appends d920dee→4f00e5c from remote baselinece3; main/workflows unchanged. Local75pass/1skip after isolating credential fixture environment; no cloud requests. Frozen inputs1835files, complete local bundle retained. Native early POSIX and fixed media preparation passed.
- Independent cheap launcher regression reproduces frozen audio/video children entering inherited macos-desktop GUI audit before worker dispatch. Minimal Mac-only early dispatch now passes both roles plus startup-boundary suite16tests. Native causal evidence from run1 remains pending; this edit is not in run1. Four-format timing/text verification and empty-list rejection prepared for subsequent source.

- Additional run1 completed strict failure:36965034989/attempt1. Media/app/Unicode startup/model/Home/new-media restart passed. Original recognized/final/restart QA projects, failure screenshot, readiness profile and scoped logs preserved. Native audio PID21171 and21401 both show RuntimeError: destroy QApplication singleton before creating QCoreApplication. Readiness failed stage准备音频 with ENDPOINT_FAILED; videoREADY, subtitle raster and timeline hydrated. This confirms the inherited macos-desktop audit launcher order defect for this run; oldce3 lacked endpoint logs, so no exclusive old-run cause claim. ZIP472759236bytes/SHA5e9482d5fafc0a293718a9d110d5eb77878db59d411880f0e26561b98811713f preserved online, local transfer underway. Restart distinct media launched actual modelPID24119/FunASR1.4.1, no ASR primary cache hit; files/registration unchanged.
- Additional run2 accepted04:49UTC:36966259582/attempt1 at227d457083cec999ca480298f825c8e9a8815bbe. Mac-only audio/video worker early dispatch, parser-backed four-format readback and empty-list rejection. Root and exact frozen Windows77pass/1skip; complete1835file input and local bundle verified. Fresh billing878.3/2000included, gross5.28 fully discounted, repository10USDStopYes/account0StopYes; 18live artifacts3848688931bytes, one-day600MiB next upload bound and conservative620equivalent minute reserve. No billing settings changed. Two of five new slots used; others remain unspent.

- Additional run2 completed strict failure: audio early dispatch now native-proven; CoreAudio buffered192512bytes/RMS0.006346/NoError, Studio ready4384.21ms, Chinese edits/two cuts/undo-redo/save-reopen passed. Export workspace constructor fails at ffmpeg.exe under Resources instead of native installed Frameworks tool; traceback preserved. GUI subtitle/video outputs not executed; independent new-media restart passed. Run3 repair reuses platform_media.ffmpeg_tool; real workspace regression reproduces wrong root/suffix and now passes both native/Windows paths. Local70pass/1skip; no cloudAI.

- Additional run3 accepted05:08UTC:36967650706/attempt1 at84a840663e1a067fb07558360aa92537dc2b840b, ordinary parent227d4570. 79pass/1skip exact frozen Windows; private1835files/bundle verified. Fresh1012.7/2000included minutes,6.09USD fully discounted, billable0;20live artifacts4335174045bytes, futurestorage0.1523GiB-month estimate. Three of five slots used; remaining two are not automatically dispatched. Native media preparation passed; real exports pending.

- Additional run3 completed strict failure:36967650706 at84a84066. Media/app/relocation/startup/model/Home/restart passed; Studio waiting fails. Audio buffered192512/NoError/connected; decoderdecoded18/converted2/READY but deliveredPTS0 versus requested466. Real held stdout CPU worker reproduces latest paused raster lost to heartbeat replacement; preserve pending pixel slot over heartbeats fixes real regression. Existing seek/pause/kill/recovery tests also pass11/11. No native packet capture, so distinguish observed stale follower from reproduced exact race. Run4 carries narrow shared transport fix plus separate audio readiness/request/video follower diagnostics; Windows Setup not rebuilt.

- Additional run4 accepted05:32UTC, source/workflowb407cae9f6919a2227dfa1d2d64e8c2f3119a639; ordinary parent84a84066. Exact80pass/1skip, trusted1835file source plus verified bundle. Fresh1167.7/2000included,7.02USD fully discounted/billable0,22artifacts4820538279bytes/futurestorage0.1751GiB-month. Four of five slots dispatched, one unused; no main/visibility/billing settings/Release change.

### R5 第四次原生结果与第五次输入修订（2026-10-02 06:02 UTC）

run 36969434185 / b407cae9：搬移启动、正式 SenseVoice、Studio 音频与帧缓冲、中文编辑、两次剪切、撤销重做、保存重开、ASS/JSON/SRT/TXT 实际按钮导出及回读通过。短视频渲染实际失败：包内 FFmpeg 9.0.2 没有 ass 滤镜，后续视频解码验收未执行。保留真实 app 与全部已有效证据。

最后一轮选定同一官方 core commit 的 ffmpeg-full 9.0.2_0 arm64_sequoia bottle；配方及归档摘要见 packaging/macos/MEDIA_INPUTS.md 和 MEDIA_LOCK_DELTA-run5.json。Homebrew 按锁处理依赖/重定位，keg-only 路径密封使用；安装真实滤镜与搬移包真实滤镜分别核对。显式收集 full keg dylib，解决 PyInstaller 相同 basename 首条优先机制，禁止仅重排执行文件制造保证。定向本地测试 84 passed / 1 skipped（含真实 PyInstaller 去重回归）；原生结论等待最后一次实际 CI。第五次额度读取 1302/2000、gross/discount 7.82、billable 0；仓库 Actions10USD/account0USD StopYes 原样保留，没有改预算。

- 第五场36971433917/attempt1/job110726050051于05:58UTC接受，source与workflow6bab5e71cffc2496137f518eb484d35ebb2ada89，普通parent b407cae9。准确冻结84pass/1skip；1836项私有输入及bundle4ef56c8b…502e1逐项验证，原开发HEAD/index未动。五槽均已使用，不自动第六场；初始运行中不宣称视频已修复。

### 最终第五场与本地修订（06:05 UTC）

第五场36971433917/6bab5e71严格失败于媒体前门，无app；原生输出明确FFmpeg9两列TS/..，自有解析器三列假设误报七种所需滤镜缺失。准确full bottle、keg/receipt/core、FFmpeg路径摘要/arm64/9.0.2记录均保留；mpv最终身份步骤因前置失败未执行。修改解析兼容两/三列且保留I/O表格语法约束，用完整原生日志回放通过、85项本地回归通过1跳过；不是第六场或原生成功。首复测84通过/1跳过/1个Windows临时venv清理锁失败XML保留，独立6项与全套复测通过。真实Studio截图主预览黑色另记未验明，不能用独立机制探针替代。所有5 run与对象/branch/source/workflow/artifacts登记入最终HANDOFF/BUILD_VALIDATION/SOURCE_LINEAGE/REMOTE_OBJECTS，最后账单应付0，预算原样，无公开发布。完整目标未达成，plan保持active。

- 最终封存：四app/五诊断全部官方digest与成员/CRC通过；后修订完整私有61ee0118/1836输入/bundlefaf7182e…be3f本地保留，未推送/未CI。有限C2480载荷/2483ZIP成员，139链接/范围/SHA/CRC通过，16变化/3新增/0移除，139317636bytes/SHAce4d8db1…52cfe；本地f532bf2c与2480原blob一致，旧C1dd862e9…e1951保持。HANDOFF/BUILD_VALIDATION/REMOTE_OBJECTS/SOURCE_LINEAGE与五场完整运行证据齐备，完整产品目标仍有视频与实际主预览未验明，plan继续active。

## 继续授权：直到成功或实际新增计费10USD（2026-10-02）

用户直接授权继续CI，替代前轮固定次数限制。只顺序运行新准确源码，无自动rerun；启动前读取实际账单及未结算保守成本，单job最长60分钟，累计新增计费最多10USD，到成功停止。先使用完整私有61ee0118的已验证解析修订；媒体full库/搬移/视频与Studio黑色主预览需要分别原生证据。新目录tmp/macos-continuation-20261002与releases/0.5.0-macos-continuation-20261002-r6，旧r5封存保持。初始账单1322.7/2000、gross7.95全部折扣、应付0，账号Actions0USD/仓库10USD StopYes；本次首场免费reserve足够。付费前按最新授权核对必要Actions限额，不增加10USD上限或改其他产品预算。

- 续测run1 36973039995/attempt1/job110730885963于06:19UTC接受，准确source/workflow61ee011849f235c55e316a72d8a9ed4b8c40132f，普通追加parent6bab5e71；媒体取得/安装/滤镜前门原生通过，当前真实app构建中。首场账单1322.7/2000 included、gross/discount7.95/应付0，无预算修改，main与旧工作流保持。原生结果待证。
- Studio共用启动仍无条件winId()，会将Mac Qt画布提升native，独立机制smoke直接给controller因此未覆盖正式启动。准备窄修订Qt backend使用0句柄，Windows保持winId；本地真实Qt启动边界与彩色decoded/黑色composed像素反事实回归，并为下一准确源码添加ready/两侧cut/reopen的解码与画布PNG/状态。该调用是代码实证，与旧Mac黑色截图因果尚待原生，不能预先宣称修复。

- 2026-10-02续测本地窄修订：Mac Qt controller启动以0句柄避免共用winId将画布提升native；Windows仍使用原native句柄。正式GUI审计以原有彩色视频fixture分别保存/检查decoded与composed画布，在ready/剪切两侧/reopen取证，黑色即严格失败，不以字幕变换框或缓冲READY代替真帧。89定向通过/1平台跳过，原生证据待续测。

- 续测run1 36973039995/61ee0118原生job严格success；真实app485592880bytes/SHA c2c84ae1adc745b36c0ac96d494ea2d1b66ea933eeb5deee7854642f9afd2537。固定full媒体取得/安装/搬移滤镜、冷GUI正式模型/Home/Studio编辑两剪切保存重开、四字幕实际按钮、12s/360帧音视频完整解码及新媒体重启通过；成片实际读图中文清晰。实际02-reopen与cut截图主预览仍黑，完整用户GUI未达成功，不能以job绿停止。回执11212875653/15181044bytes/DC01FF90...d793已digest验证保全；app下载中。
- 依据本轮用户直接10USD授权，账户Actions预算0→10USD，StopYes/通知保留，仓库Actions10及其他产品0保持。已验证预算列表并保存actions-budget-10usd.jpg，没有购买/新增runner/AI。账单gross/discount7.95、应付0显示有滞后；前场实际12取整min最高0.744USD纳未结算储备，下一场60min最高3.72，合4.464<10；27live artifacts5807589956bytes未来留存估计0.18865GiB-month，应用及回执600MiB/1天，不删旧artifact。
- 续测run2输入e0e8c5ceb360bc0d53f400709b7cb654179100e8/parent61ee0118已经冻结；根及准确冻结均89pass/1skip，1836输入逐SHA和完整bundle d245ddd0...73d1 verified，原开发HEAD/index保持。窄修订避免Qt canvas.winId并新增实际彩色画布门；即将普通追加/唯一dispatch，不移植61ee成功结果。

- 续测run2 36974301563/attempt1/job110734687464于06:34:51UTC准确workflow/source e0e8c5ceb360bc0d53f400709b7cb654179100e8接受；普通append from61ee，main/旧CI不变，无停用和恢复的多余动作。媒体前门原生已过，app构建中；不自动重跑。原生Qt日志确认首场收到decoded22/PTS0.7，但整窗截图黑，当前原生画布像素证据等待。

- 第二场36974301563/e0e8c5ce严格failure在真实Studio ready像素门：decoded640x360彩色0.990723，frame_sequence148/painted59，canvas/surface均非native且visible，但composed298x305彩色0；last_error空。所以winId避免native非充分根因，保留这一反证。应用485597225bytes/SHA350194b52016cf562a92138d3c149f63c8a75cc13968e4e5672a192c68354bef归档/搬移/启动通过；正式GUI模型/Home、新媒体restart通过；编辑/四字幕/视频因真实像素前置失败未执行。诊断13229226bytes/artifact11212742394/SHAd80e7c05...5797保全。
- 生产SubtitlePositionOverlay.paintEvent的Source透明清空在Qt同backing store擦除底层视频已本地真实widget复现：无控件彩色0.8125、显示后0、隐藏后0.8125；在Qt backend只SourceOver画句柄可恢复三阶段0.8125。Windows mpv原透明Source clearing保留。新定向试验首次89pass1skip1failure因反事实移动句柄2.3%彩色被误要求绝对0；修正为上方原绿色像素确实清空/句柄范围<5%，完整90pass1skip。不放宽Mac生产10%彩色门；第三場待准确冻结/预算核对/原生。

- 第三場36975908980/attempt1/job110739579529于06:54:39UTC准确workflow/source cfe9b13dafa7c4aa068034a7a9fd9fcf601c6f1b接受，普通parent e0e8；90本地和90准确冻结通过1跳过（CaptionScene slot既有警告记录），1836逐SHA及bundle1e32cde4...46dc2全验。fresh账单1581/2000、gross/discount9.50/应付0；账号Actions10StopYes及repo10保持，两个已结束job25取整min最高1.55保守未结算+新场最高3.72=5.27<10。29live artifacts6306416627bytes/storagefuture0.21159GiB-month，未删除原始远端对象。


## Native success milestone (2026-10-02 07:12 UTC)

Third continuation run36975908980/attempt1/job110739579529, workflow/source cfe9b13dafa7c4aa068034a7a9fd9fcf601c6f1b strictly passed. Four actual composed colour fractions0.641113/0.647949/0.648682/0.617432 with decoded0.98877–0.991455; owned original PNGs and whole-window reopened screenshot visually inspected, video and Chinese shown. 35Studio checks including actual four buttons/parser and12s360frameH.264/AAC output pass; edited Chinese actual frame inspected, RMS0.044796/full decode. Another10s media normal restart invokes actual model with no primary cache reuse and unchangedruntime/models/registration. SenseVoiceoriginalto白 bias preserved, no quality claim.

Windows/nativeQt overlay narrow regression90pass1skip root/exact input; native89pass2platformskip. SkipSource clear onlyonQt confirmed; second-run nonnative/decodedcolour/composedblack counterevidence preserved. Exact1836file input/bundle verified before ordinary private append; no main/defaultworkflow sync/oldCI pause needed.

Final fresh billing1725.7/2000included,gross10.37 fullydiscounted,billable0 (displaylag); compute12+13+14min grossmax2.418, allcurrentfuturestorage0.03882USD upperbound below10. Account/repo10StopYes, otherbudgets0 unchanged. SuccessstoprecordCI_STOP_DECISION.json, no fourth run.


## Final acceptance review and local completion (07:27 UTC)

All required bounded criteria met:real interpreter identity regression; same-entry install/registry/production worker; safe frozen and external routing; exact fixed private source/workflow and officialActions; fresh billing/storage/cost protection; app before optionaltests; accurate independent native layers; affectedWindows tests; downloaded officialouterdigest/memberSHA/size/innerCRC; remote HANDOFF/objectlineage and permittedC.

All3realapps/receipts preserved. Latest122selectedfiles/501350142bytes,app485597331bytes/SHA643070ba92ae46233e5a802963b2c9723606cec0cd97f926ef738bf7c1236b94/18733membersCRC. C139322378bytes/SHAe61ac5f93c7a7380e51b2081aa5d1d2501b5efd02af32dd16cc8224469225e36,2480payload/2483members,8changed0new0removed,139links/scope/CRC/memberSHA; rawreview6035f89f7cf344d30599da73917839141d43214b verifies2480sourceblobs. SixchangedPythonfiles exactlymatchnativecfe9b13d input; resultdocsareonlypost-nativechange. Oldr5C/README/GPL/demo preserved; noprivatebrand/sample/history/runtime/app inC.

Restart actualPID25857/7.365sload/3.400sinference distinctfrominitialPID23821/15.702sload/3.176sinference. Bothsuccessfullyloadweights/forward; laterincremental_manifestprimarycacheevents reusejust-producedchunk, not evidencewholetaskoldcacheonly. LegacyhardcodedCUDAeventmetadata remainsalimit, noGPUnonexistenceclaim.

Successreachedafter3newattempt1runs, no4th. CompleteR6HANDOFF/BUILD_VALIDATION/SOURCE_LINEAGE/REMOTE_OBJECTS/privatebundles/sourcefreezes/cost/proof preserved. OptionalfullMPS/humanlistening/physicalIME/longtasks/notarization outsideboundedacceptance. NoWindowsSetup/Docker/VM/main/visibility/Release/oldrefs change. Plan completed after native and local artifact/C validation, not merely CIgreen.
