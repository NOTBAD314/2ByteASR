import ast
from copy import deepcopy
from pathlib import Path
from string import Formatter

import pytest

from twobyteasr import i18n


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_bound_messages_have_both_translations():
    missing=[]
    for p in (Path(__file__).parents[1]/'twobyteasr').glob('*.py'):
        if 'audit' in p.stem:continue
        tree=ast.parse(p.read_text('utf-8-sig'))
        for n in ast.walk(tree):
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in ('bind_text','tr'):
                index=1 if n.func.id=='bind_text' else 0
                if len(n.args)>index and isinstance(n.args[index],ast.Constant) and isinstance(n.args[index].value,str):
                    key=n.args[index].value
                    if any('\u4e00'<=c<='\u9fff' for c in key):
                        for lang in ('en','ja'):
                            if key not in i18n._TRANSLATIONS[lang]:missing.append((p.name,n.lineno,lang,key))
    assert not missing,missing


def test_complete_format_specifications_match():
    def fields(s):return sorted((name,spec,conv) for _,name,spec,conv in Formatter().parse(s) if name is not None)
    from twobyteasr.i18n_catalog import STRINGS
    for source,pair in STRINGS.items():
        for translated in pair:assert fields(source)==fields(translated),(source,translated)


def test_dynamic_status_replaces_previous_capture(app):
    from PySide6.QtWidgets import QLabel
    label=QLabel('等待')
    i18n.apply_ui_language(label,'en')
    label.setText('已完成')
    i18n.apply_ui_language(label,'ja')
    assert label.text()==i18n.translate('已完成','ja')
    label.setText('原始服务错误xyz')
    i18n.apply_ui_language(label,'en')
    assert label.text()=='原始服务错误xyz'


def test_binding_does_not_replace_tooltip_or_editor_content(app,monkeypatch):
    from PySide6.QtWidgets import QLabel,QLineEdit,QWidget
    root=QWidget();label=QLabel(root);edit=QLineEdit(root)
    monkeypatch.setattr(i18n,'_CURRENT_LANGUAGE_CACHE','zh')
    i18n.bind_text(label,'最近：{name}',name='游戏剪辑第一版')
    label.setToolTip('说话人管理');edit.setText('全部');edit.setPlaceholderText('输入主题或设计要求…')
    for lang in ('en','ja','zh'):
        i18n.apply_ui_language(root,lang)
        assert '游戏剪辑第一版' in label.text()
        assert label.toolTip()==i18n.translate('说话人管理',lang)
        assert edit.text()=='全部'


def test_combobox_switch_has_no_business_callbacks_or_data_changes(app):
    from PySide6.QtWidgets import QComboBox
    combo=QComboBox();combo.addItem('纯色','solid');combo.addItem('关闭','off');combo.setCurrentIndex(1)
    emitted=[];combo.currentTextChanged.connect(emitted.append)
    for lang in ('en','ja','zh'):
        i18n.apply_ui_language(combo,lang)
        assert combo.currentData()=='off' and combo.currentIndex()==1
    assert emitted==[]
    combo.clear();combo.addItem('说话人管理','speakers')
    i18n.apply_ui_language(combo,'en')
    assert combo.currentText()=='Speaker Management'
    assert combo.currentData()=='speakers'


def test_user_labels_and_table_content_are_opaque(app):
    from PySide6.QtWidgets import QLabel,QTableWidget,QTableWidgetItem
    label=i18n.user_text(QLabel('全部'))
    table=QTableWidget(1,1);table.setItem(0,0,QTableWidgetItem('说话人管理'))
    i18n.apply_ui_language(label,'en');i18n.apply_ui_language(table,'en')
    assert label.text()=='全部'
    assert table.item(0,0).text()=='说话人管理'


def test_application_refresh_handles_item_view_overloads(app):
    from PySide6.QtWidgets import QWidget,QListWidget
    from twobyteasr.i18n_widgets import refresh_application
    root=QWidget();view=QListWidget(root);view.addItem('用户内容')
    refresh_application('en')
    assert view.item(0).text()=='用户内容'


def test_default_names_localize_without_mutation(tmp_path,monkeypatch):
    from twobyteasr.studio_project import SubtitleProject,StudioMedia,save_project
    from twobyteasr.project_display_name import display_project_name
    folder=tmp_path/'未命名工程 30';folder.mkdir()
    path=folder/'未命名工程 30.2byteproj'
    project=SubtitleProject(media=StudioMedia(path='',display_name='未命名工程 30'))
    save_project(project,path);before=path.read_bytes();state=deepcopy(project.studio_state)
    for lang,name in [('zh','未命名工程 30'),('en','Unnamed Project 30'),('ja','無題のプロジェクト 30')]:
        monkeypatch.setattr(i18n,'_CURRENT_LANGUAGE_CACHE',lang)
        assert display_project_name(path=path)==name
        assert display_project_name(path=path,project=project)==name
        assert path.read_bytes()==before and project.studio_state==state
    project.studio_state['project_name']='未命名工程 30'
    assert display_project_name(path=path,project=project)=='未命名工程 30'
    project.studio_state['project_name']='游戏剪辑第一版'
    assert display_project_name(path=path,project=project)=='游戏剪辑第一版'


def test_uncertain_offline_names_are_not_guessed(tmp_path,monkeypatch):
    from twobyteasr.project_display_name import display_project_name
    monkeypatch.setattr(i18n,'_CURRENT_LANGUAGE_CACHE','en')
    assert display_project_name({'path':str(tmp_path/'未命名工程 30.2byteproj'),'name':'未命名工程 30'})=='未命名工程 30'
