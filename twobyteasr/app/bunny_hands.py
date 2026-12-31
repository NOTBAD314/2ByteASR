"""Risk and user-visible consent for one concrete batch. Never change the external server's grants."""
from __future__ import annotations

from copy import deepcopy
import re

from . import bunny_permissions as permissions

READ = frozenset("""status get_status list_projects get_cues search search_cues get_speakers alignment_status
get_alignment_status list_glossaries search_glossary get_chapter_bar get_plan_status get_cut_context
get_review_summary inspect_timeline_layers get_job list_looks_presets puppet_list_layers puppet_get_structure
puppet_get_bounds puppet_observe_snapshot puppet_render_preview_strip find_footage import_caption_theme
get_editing_guide list_edits list_notes list_effects list_sounds look_at_timeline render_preview read_code_clip""".split())
PAID = frozenset("""generate_caption_theme start_glossary_proofread start_sentence_refine""".split())
ALWAYS = frozenset("""start_recognition export export_subtitles export_video export_caption_theme
save_project create_media_project puppet_import_asset apply_cut_sheet cancel_job cleanup_stutter puppet_decompose_image""".split())
EDITS = frozenset("""set_caption_style apply_chapters apply_chapter_bar_look add_overlay_clip import_lottie
set_clip_crop set_clip_transform set_motion_modifier create_adjustment_layer set_parent clear_parent
bind_to_mask_anchor apply_looks_preset configure_looks_toolchain grade_clip run_edit_plan apply_plan undo_plan
puppet_auto_rig puppet_apply_physics_preset puppet_setup_parameter_rig
puppet_bind_speech_animation puppet_edit_transaction
camera_move add_effect add_transition add_sounds lower_loud_lines withdraw_edits apply_pause_cuts
split_clip trim_clip move_clip delete_clip cut_out set_clip_speed set_blend_mode set_fade
place_code_clip answer_notes""".split())
HIDDEN = ('revision', 'project_id', 'wait_seconds', 'code_id')          # of no use to the person who is asked
PICTURES = ('puppet_observe_snapshot', 'puppet_render_preview_strip', 'look_at_timeline', 'render_preview')


def destructive(value):
    if isinstance(value,list):
        return any(destructive(v) for v in value)
    if isinstance(value,dict):
        return any((k in ('op','action','type','kind','operation','method') and
                    re.search(r'delete|remove|erase|cut|clear|overwrite|save|export', str(v), re.I))
                   or (k.startswith(('remove', 'delete', 'overwrite')) and v)
                   or destructive(v) for k,v in value.items())
    return False


def risk(method, params):
    if method=='apply_cut_sheet' and params.get('action','preview')=='preview':
        return 'read'
    if method in ALWAYS or destructive(params):
        return 'always'
    if method in READ or method.startswith('preview_') or method=='detect_speech_pauses':
        return 'read'
    if method in ('propose_chapters','design_chapter_bar_look'):
        return 'paid' if params.get('use_ai') else 'read'
    if method in PAID or params.get('use_ai'):
        return 'paid'
    if method in ('open_project','draw_code_clip'):              # a drawing waits outside the project until it is placed
        return 'navigate'
    if method in EDITS:
        return 'edit'
    return 'always'


def check_mcp(method, params, values, *, confirmed=False):
    if not values['read_subtitles'] and method not in ('status','get_status'):
        raise PermissionError('兔白没有读取字幕的权限')
    if method in ('get_job','get_review_summary','list_projects','open_project') and not values['read_diagnostics']:
        raise PermissionError('兔白没有读取记录的权限')
    if needs_sight(method,params) and not values.get('see_screen'):
        raise PermissionError('没有看画面的权限')
    kind=risk(method,params)
    if values['level']=='guide' and kind!='read':
        raise PermissionError('只指路模式不能执行修改')
    if not confirmed and requires(kind,values):
        raise PermissionError('需要先在聊天中按「帮我做」确认本次操作')


def needs_sight(method,params):
    """Whether her AI is shown something of the user's. A card she draws herself is not, unless their pictures are in it;
    without the permission it is drawn all the same and only its pictures are kept back (bunny_mcp._pictures)."""
    return method in PICTURES or bool(params.get('observe')) or method=='draw_code_clip' and bool(params.get('images'))


def requires(kind,values):
    if kind=='always':
        return True
    if kind=='paid':
        return not (values['level']=='auto' and values['allow_paid'])
    return kind=='edit' and values['level']!='auto'


def classify(window,name,args,values):
    from .bunny_tools import TOOLS,resolve
    if name=='local_mcp':
        method=str(args.get('name') or '')
        params=args.get('arguments') or {}
        if not isinstance(params,dict):
            raise ValueError('工具参数无效')
        check_mcp(method,params,values,confirmed=True)
        if method=='apply_plan':
            from .bunny_mcp import plan_kind
            if plan_kind(window,params.get('plan_id'))=='glossary':
                return 'always'
        return risk(method,params)
    tool=resolve(TOOLS[name],window,args)
    why=permissions.refusal(tool,values)
    if why:
        raise PermissionError(why)
    if name=='replace_text' and not str(args.get('replace') or '').strip():
        return 'always'
    if name in permissions.ALWAYS_ASK or tool.persistent or destructive(args):
        return 'always'
    if tool.paid:
        return 'paid'
    if tool.edit or name in ('set_in_out','clear_in_out'):
        return 'edit'
    return 'navigate' if tool.acts else 'read'


LABELS = dict(save_project='保存当前工程到磁盘',set_caption_style='修改共享字幕样式',apply_chapters='套用章节与进度条',
              apply_chapter_bar_look='修改章节进度条外观',apply_plan='套用预览中的修改',undo_plan='撤销预览中的修改',
              start_recognition='开始识别素材',export_video='导出视频',apply_cut_sheet='套用剪辑稿并保存',
              generate_caption_theme='生成字幕主题',export_caption_theme='导出字幕主题',apply_pause_cuts='剪掉停顿',
              set_clip_transform='设置片段变换',set_clip_crop='裁剪片段',grade_clip='给片段调色',
              start_sentence_refine='重新断句',start_glossary_proofread='术语校对',set_in_out='设置入点和出点',
              clear_in_out='清除入点和出点',open_project='打开工程',external_list='查询外部 MCP 服务',
              run_edit_plan='执行时间轴编辑',select_cue='选中字幕',seek='移动播放头',
              camera_move='移动镜头',add_effect='加画面效果',add_transition='加转场',add_sounds='加声音',
              lower_loud_lines='压低喊叫的台词',withdraw_edits='撤掉兔白的剪辑',split_clip='切开片段',trim_clip='剪短片段',
              move_clip='移动片段',delete_clip='删掉片段',cut_out='删掉一段时间，后面往前接',set_clip_speed='改片段速度',
              set_blend_mode='改混合方式',set_fade='淡入淡出',add_overlay_clip='叠加画面',import_lottie='加 Lottie 动画',
              draw_code_clip='画图卡',place_code_clip='放图卡',answer_notes='回复你留的意见',
              create_adjustment_layer='加调整图层',set_motion_modifier='加循环动作',set_parent='让图层跟随',clear_parent='取消跟随',
              bind_to_mask_anchor='跟随蒙版',apply_looks_preset='套用外观',configure_looks_toolchain='调整外观',
              export_subtitles='导出字幕',create_media_project='新建工程',cleanup_stutter='清理口吃和重复',cancel_job='取消任务',
              puppet_import_asset='导入木偶素材',puppet_decompose_image='把图片拆成木偶图层',puppet_auto_rig='给木偶装骨骼',
              puppet_apply_physics_preset='给木偶加摆动',puppet_setup_parameter_rig='设置木偶参数',
              puppet_bind_speech_animation='让木偶跟着说话动',puppet_edit_transaction='修改木偶')
FIELDS = dict(style_id='样式',font_size='字号',fill_color='填充色',color='颜色',speaker='说话人',number='字幕编号',
              start='开始',end='结束',time='时间',width='宽度',height='高度',name='名称',path='路径',scope='范围',
              clip_id='片段',track_id='轨道',target='目标',prompt='要求',text='原文',title='标题',start_ms='毫秒',
              start_s='开始（秒）',end_s='结束（秒）',at_s='时间（秒）',to_s='移到（秒）',from_s='从素材的（秒）',in_s='开头（秒）',
              out_s='结尾（秒）',duration_s='时长（秒）',hold_s='停留（秒）',back_s='退回（秒）',fade_in_s='淡入（秒）',
              fade_out_s='淡出（秒）',
              zoom='倍数',x='横向',y='纵向',w='宽',h='高',centre='移到正中',drift='停留时再推',ease='快慢',speed='速度',
              effect='效果',look='样子',mode='方式',what='对象',params='细节',region='只盖一块',outside='只盖外面',shape='形状',
              feather='边缘柔化',left='左',right='右',top='上',bottom='下',zoom_to_fill='放大填满',reset='恢复原样',invert='反选',
              position='位置',position_x='横向位置',position_y='纵向位置',scale='大小',scale_x='横向大小',scale_y='纵向大小',
              rotation='旋转',opacity='不透明度',anchor_x='横向中心',anchor_y='纵向中心',fit_mode='适应方式',fit='适应方式',
              group='部位',kind='种类',affect_below='作用于下面的画面',edge_mode='边缘',shutter_angle='快门角度',
              transform='变换',parent_clip_id='跟随',mask_clip_id='蒙版片段',mask_id='蒙版',follow_size='跟着变大小',
              cue_ids='字幕',preset_id='外观',strength='强度',tools='工具',on='打开',replace='替换',grade='调色',merge='合并',
              steps='步骤',label='名称',sounds='声音',sound='声音',file='文件',land='对准',role='用途',offset_db='音量微调',
              moment='画面',to_db='压到分贝',ids='条目',media_path='文件',audio='带声音',track='轨道',sheet='剪辑稿',
              action='动作',job_id='任务',candidate_ids='停顿',why='原因',code_id='图卡',seconds='时长（秒）',asked='可以动你自己改过的',
              answers='回复')


def describe(window,name,args):
    from .bunny_tools import pending_summary,TOOLS
    if name=='external_call':
        return f"调用外部服务 {args.get('server')} 的 {args.get('name')}，传送 "+values_text(args.get('arguments',{}))
    if name=='local_mcp':
        name,args=args.get('name',''),args.get('arguments') or {}
        if not isinstance(args,dict):
            return '本机工具参数无效'
        if name=='apply_cut_sheet':
            if args.get('action','preview')=='preview':
                return '检查剪辑稿'
            sheet=args.get('sheet') or {}
            if isinstance(sheet,dict) and isinstance(sheet.get('shots'),list):
                return f"按剪辑稿「{str(sheet.get('title') or '未命名')[:48]}」重排当前时间轴的 {len(sheet['shots'])} 个镜头，并写入工程旁的剪辑稿文件"
        if name=='apply_chapters':
            chapters = args.get('chapters') or []
            names = [f"{c.get('start_ms',0)/1000:g} 秒「{c.get('title','')}」" for c in chapters
                     if isinstance(c,dict) and type(c.get('start_ms',0)) in (int,float)]
            return '设置章节进度条 '+'、'.join(names)
        if name in ('apply_plan','undo_plan'):
            from ..local_mcp.mcp_approval import describe as plan_description
            bridge=getattr(window, '_bunny_bridge', None)
            entry=bridge.plans.get(str(args.get('plan_id'))) if bridge else None
            if entry:
                return LABELS[name]+' '+plan_description(entry)
        if name=='run_edit_plan':
            return '；'.join(describe(window,'local_mcp',dict(name=step.get('tool'),arguments=step.get('args')))
                            for step in args.get('steps') or () if isinstance(step,dict))
        if name=='draw_code_clip' and not args.get('ticket'):
            images=args.get('images')
            return (LABELS[name]+f"「{str(args.get('name') or '未命名')[:48]}」"+(
                '，用到图片 '+'、'.join(str(path) for path in images.values()) if isinstance(images,dict) and images else ''))
        if name=='answer_notes':
            return LABELS[name]+' '+'；'.join(('改了：' if answer.get('done') else '没改：')+str(answer.get('say') or '')[:100]
                                          for answer in args.get('answers') or () if isinstance(answer,dict))
        title=LABELS.get(name)
        if not title:
            from .bunny_mcp import catalog
            entry=catalog().get(name)
            title=(entry.description or '').split('.')[0][:66] if entry else '执行工程操作'
        return title+' '+values_text(on_screen(window,args))
    if name=='shift_timing' and args.get('number'):
        return pending_summary([(name,args)],window).replace('选中的',f"第 {args['number']} 条")
    if name=='edit_cue' and args.get('number') and args.get('speaker') and 'text' not in args:
        return f"第 {args['number']} 条说话人改为「{args['speaker']}」"
    if name=='replace_text' and args.get('number'):
        return f"第 {args['number']} 条「{args.get('find','')}」改为「{args.get('replace','')}」"
    if name in ('apply_style','edit_cue'):
        return ('修改字幕外观' if name=='apply_style' else '修改字幕')+' '+values_text(args)
    if name in ('edit_file','change_terms','write_file'):
        from .bunny_tools import pending_details
        return pending_details([(name,args)],window)
    if name in ('open_place','open_page','open_window'):
        from .bunny_tools import _place_entries
        key=args.get('key') or args.get('page') or args.get('name')
        entry=_place_entries(window).get(key) if name=='open_place' and isinstance(key,str) else None
        return '打开'+str(getattr(entry,'title',None) or TOOLS[name].choices.get(str(key)) or key)
    if name=='save_project':
        return '保存当前工程到磁盘'
    if name in LABELS:
        return LABELS[name]+' '+values_text(args)
    title=pending_summary([(name,args)],window)
    if title==name:
        title=TOOLS[name].summary.split('。')[0][:55]+' '+values_text(args)
    return title


def on_screen(window,value):
    """Clips, tracks and effects by the names the user sees, instead of by their ids."""
    from ..design.card_grid import split_title
    from ..playback.video_effects_catalog import CATALOG
    from ..timeline.cut_compile import clip_name
    from .bunny_tools import _built
    project=getattr(_built(window,'studio'),'project',None)
    assets={asset.asset_id:asset for asset in getattr(project,'media_pool',())}
    names={ident:split_title(preset.title)[0] for ident,preset in CATALOG.items()}
    for track in getattr(project,'video_tracks',()):
        names[track.id]=track.name
        names.update((clip.id,clip_name(clip,assets.get(clip.asset_id))) for clip in track.clips)
    if project is not None and isinstance(value,dict) and value.get('ids'):         # the rows of 「AI 剪辑」
        from ..timeline.edit_ledger import rows
        names.update((row['id'],f"「{row['what']}」（{row['start_ms']/1000:g} 秒）") for row in rows(project))

    def named(item):
        if isinstance(item,dict):
            return {key:named(part) for key,part in item.items()}
        if isinstance(item,list):
            return [named(part) for part in item]
        if isinstance(item,str):
            return names.get(item) or re.sub(r'^@(\d+)$',r'第 \1 步的结果',item)
        return item
    return named(value)


def values_text(args):
    if isinstance(args,list):
        return '、'.join(values_text(x) for x in args)
    if isinstance(args,bool):
        return '是' if args else '否'
    if isinstance(args,float):
        return f'{args:.3f}'.rstrip('0').rstrip('.')
    if not isinstance(args,dict):
        return str(args)[:100]
    parts=[]
    for k,v in args.items():
        if k in HIDDEN or v in (None,'') or (k=='asked' and not v):
            continue
        if k not in FIELDS and re.search('key|secret|password|token|code|base64',k,re.I):
            parts.append('敏感参数已隐藏')
        elif isinstance(v,(list,dict)):
            parts.append(values_text(v))
        else:
            parts.append(FIELDS.get(k,k)+' '+values_text(v))
    return '、'.join(parts)


def review(chat,reply,turn):
    """Stop before the first effect in a mixed batch. Approval is scoped to the exact bound calls."""
    from .bunny_tools import edit_context,ToolError
    from .bunny_persona import BunnyReply
    from .bunny_ui_control import bind_confirmation
    values=permissions.load()
    rows=[]
    try:
        from .bunny_progress import validate_relative
        from .bunny_readback import cut_twice
        if cut_twice(reply.tools):
            raise ToolError(cut_twice(reply.tools))
        for name,args in reply.tools:
            validate_relative(chat,name,args)
            kind=classify(chat.window_,name,args,values)
            if name in ('ui_set','ui_press'):
                args=bind_confirmation(chat.window_,name,args)
            rows.append((name,deepcopy(args),kind))
    except (PermissionError, ValueError, ToolError) as exc:
        # A refused call must never acquire authority from an approved sibling.
        chat._tool_rounds += 1
        receipts = [f'- {name}：本批未执行。{exc}' for name,_ in reply.tools]
        chat.action_log.extend(receipts)
        chat._continue_tool_turn(turn,receipts,[],[])
        return True
    # An edit followed by an explicit save may arrive as several separate
    # native messages. Collect the user's whole proposal before asking once.
    draft=chat._progress.draft
    if draft and (draft['context']!=edit_context(chat.window_) or draft['values']!=values):
        chat._progress.draft=None
        from .bunny_progress import status
        status(chat,'工作台刚才变了，之前说的那步我没动。')
        return True
    import dataclasses
    from ..subtitle_rules.chinese_script import to_simplified
    request=to_simplified(chat._question)
    wants_save=(re.search(r'存档|存盘|保存|\bsave\b',request,re.I)
                and not re.search(r'(不|别|勿|不要|不用|取消).{0,4}(存|保存)|don.t save',request,re.I))
    project_actions={'shift_timing','rename_speaker','edit_cue','replace_text','merge_cues',
                     'apply_style','show_speaker_names','set_in_out','clear_in_out','cut_range'}
    if draft:
        rows=draft['rows']+[r for r in rows if r not in draft['rows']]
    if (values['level']=='ask' and wants_save and rows and not any(n=='save_project' for n,_,_ in rows)
            and all(n in project_actions for n,_,_ in rows) and (not draft or len(rows)>len(draft['rows']))
            and len(rows)<4):
        chat._progress.draft=dict(rows=rows,context=edit_context(chat.window_),values=values)
        chat._tool_rounds+=1
        chat._continue_tool_turn(turn,[f'- {n}：已加入提议，尚未执行。请在下一轮一次提交其余明确操作和最后的 save_project，程序合并确认。'
                                       for n,a in reply.tools],[],[])
        return True
    chat._progress.draft=None
    if any(n=='ai_refine' for n,_,_ in rows) and len(rows)>1:
        from .bunny_progress import status
        status(chat,'断句得单独跑，跑完我再问你要不要保存。')
        return True
    if not any(requires(kind,values) for _,_,kind in rows):
        return False
    calls=sorted(((n,a) for n,a,_ in rows),key=lambda call:call[0]=='save_project')
    if draft:
        from .bunny_progress import plan_steps
        plan_steps(chat,calls)
    labels=[describe(chat.window_,n,a) for n,a,k in rows if k != 'read']
    impact=[]
    if any(k=='edit' for _,_,k in rows):
        impact.append('工程改动可撤销')
    if any(k=='paid' for _,_,k in rows):
        impact.append('会用 AI 额度')
    if any(k=='always' for _,_,k in rows):
        impact.append('写进文件或发到外面的部分撤销不了')
    text='；'.join(label.strip() for label in labels)+'。'+'，'.join(impact)+'。'
    from . import bunny_audit
    for n,a,k in rows:
        if requires(k,values):
            bunny_audit.record(n,{},'- '+n+'：还没做，等待用户确认。')
    chat._pending_edits=deepcopy(calls)
    chat._pending_context=edit_context(chat.window_)
    chat._hands_pending=(dataclasses.replace(reply,tools=tuple(calls)),turn,values,text,chat._generation)
    chat._set_busy(False)
    chat._show_pending=True
    chat._show_undo=bool(chat._undo_batch)
    if chat._undo_batch:
        chat._last_undo=list(chat._undo_batch)
    chat.say(BunnyReply(lines=[text]))
    chat.reveal_all()
    return True



def continue_mixed(chat,reply,turn,background,rest,receipts,images,confirmed):
    """Run an ordered prefix without buying an extra model turn or expanding consent."""
    from dataclasses import replace
    from .bunny_chat import BunnyChatWorker, _LIVE_WORKERS
    from .bunny_mcp import GuiCalls
    from .bunny_tools import edit_context
    generation=chat._generation
    owner=edit_context(chat.window_)
    undo_count=len(chat._undo_batch)
    values=permissions.load()
    worker=BunnyChatWorker(chat.settings, [], background=background, receipts=receipts,
                           session=chat._native_session, ai_ready=chat.ready)
    worker._hands_confirmed=confirmed
    worker._hands_only=True
    worker._images_before=len(images)               # they come before its own when the turn is sent
    chat._approved_background=None
    chat._worker=worker
    worker._gui=GuiCalls(chat,worker)
    _LIVE_WORKERS.add(worker)

    def resume(rows):
        if generation!=chat._generation or chat._worker is not worker:
            return
        nonlocal images
        images=[*images,*worker._images]              # what the tools of this batch gave to look at
        refused=any('：未确认成功' in r or '：没做成' in r or '：没有读取' in r for r in rows)
        if not rest:
            chat._continue_tool_turn(turn,rows,[],images)
            return
        context=edit_context(chat.window_)
        changed=owner!=context
        if changed and len(chat._undo_batch)>undo_count:
            latest=chat._undo_batch[-1]
            changed=not (owner[:3]==context[:3] and owner[5:]==context[5:] and
                         latest.kind=='stack' and context[3]==latest.index and
                         latest.commands and context[4] is latest.commands[-1])
        if refused or changed or permissions.load()!=values or chat._progress.queued:
            rows.extend(f'- {name}：前一步未核实或权限已变，未执行' for name,_ in rest)
            chat._continue_tool_turn(turn,rows,[],images)
            return
        chat._run_tools(replace(reply,tools=tuple(rest)),turn,confirmed=confirmed,
                        prior_receipts=rows,prior_images=images)
    worker.progress.connect(lambda text: chat._set_work_status(generation,text))
    worker.batch_done.connect(resume)
    worker.failed.connect(lambda msg:chat._failed(generation,msg))
    worker.finished.connect(lambda:(_LIVE_WORKERS.discard(worker),worker.deleteLater()))
    worker.start()
