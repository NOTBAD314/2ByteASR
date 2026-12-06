"""Workbench commands of the cover editor; heavier tools load on demand.

2026-12-03 (design A): the 「工作台 ▾」 menu that held all of these is gone. The commands are still
registered here as ``editor.cover_actions`` entries (with their shortcuts and check states); the
editor shows them in the tool strip, the view menu, the layer tab and the folded 「进阶」 sections.
Pass ``menu_button`` to also get the old single menu (nothing in the app does any more)."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QLabel, QUndoView, QVBoxLayout

from .cover_widgets import style_tool_dialog


def install_workbench(editor, action, menu_button=None):
    def history():
        editor.flush_text()
        dialog = QDialog(editor)
        style_tool_dialog(dialog,'coverHistoryDialog')
        dialog.setWindowTitle('封面 · 历史步骤')
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel('点击任一步骤可回溯；继续编辑会替换其后的历史。'))
        history_view = QUndoView(editor.session.undo,dialog)
        history_view.setEmptyLabel('打开时的状态')
        layout.addWidget(history_view)
        dialog.resize(390,430)
        dialog.exec()

    def toggle(field):
        view = editor.view
        setattr(view,field,not getattr(view,field))
        view.viewport().update()
        view.setFocus()

    def command(key):
        from .cover_pro_tools import run_command
        run_command(editor,key)

    sections = [
        [('effects','图层混合与文字样式…'),('filters','图像调色与景深…'),('matte','抠出主体置顶压字'),
         ('frames','从视频选帧…'),('models','本地抠图模型…')],
        [('mosaic','马赛克笔刷'),('smear','涂抹笔刷'),('pointer','返回移动工具'),('eyedrop','屏幕吸管…')],
        [('transform','自由变换   Ctrl+T'),('duplicate_here','原位复制   Ctrl+J'),
         ('group','将选中图层编组'),('ungroup','取消编组'),('history','历史步骤…')],
        [('smart_snap','智能参考线吸附'),('safe_frame','视频安全框'),('grid','像素网格'),('rulers','画布标尺')]]
    dispatch = {'history':history, 'group':lambda:editor.session.group_selected(),
                'ungroup':lambda:editor.session.group_selected(True), 'duplicate_here':editor.session.duplicate_in_place,
                'transform':lambda:editor.view.toggle_transform()}
    for field in ('smart_snap','safe_frame','grid','rulers'):
        dispatch[field] = lambda field=field:toggle(field)
    for section in sections:
        for key,label in section:
            handler = dispatch.get(key,lambda key=key:command(key))
            item = action(key,label,lambda checked=False,handler=handler:handler())
            if key in ('smart_snap','safe_frame','grid','rulers'):
                item.setCheckable(True)
                item.setChecked(key == 'smart_snap')
    if menu_button is None:
        return None
    button = menu_button('工作台','fa5s.sliders-h',())
    menu = button.menu()
    for index,section in enumerate(sections):
        if index:
            menu.addSeparator()
        for key,label in section:
            menu.addAction(editor.cover_actions[key])
    button.setObjectName('coverProWorkbench')
    return button
