"""R5: a project that uses nothing new must keep opening in the previous versions.

The project file keeps schema_version 1 and every reader does ``SubtitleStyle(**item)``, so one unknown key is enough to
refuse the whole file. 0.8.4 (audio lanes) and 1.1.4 (speaker names) therefore write their new fields only when they are
used; 1.3.2 added ``SubtitleStyle.latin_font_family`` without that step. The names below are the fields of 1.3.1.
"""
import importlib

import pytest

KNOWN = set("""id name font_family font_size primary_color outline_color outline_width outline2_color outline2_width shadow
bold italic underline back_color border_style spacing alignment margin_l margin_r margin_v position_x position_y scale_x
scale_y font_style_name font_weight font_file font_face_index""".split())


def project_module():
    for name in ("twobyteasr.projects.studio_project", "twobyteasr.studio_project"):
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    pytest.skip("HRM: 此版沒有工程檔")


def test_a_style_without_a_latin_font_writes_no_new_key(tmp_path):
    m = project_module()
    project = m.SubtitleProject(media=m.StudioMedia(path="", duration_ms=5000), cues=[m.StudioCue("a", 0, 1000, "第一句")])
    styles = project.to_dict()["styles"]
    assert styles
    assert set(styles[0]) - KNOWN == set()
