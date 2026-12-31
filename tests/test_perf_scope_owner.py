from types import SimpleNamespace
import gc
import weakref
from twobyteasr.studio.studio_ui import SubtitleStudioPage

def test_retired_selection_scope_does_not_keep_the_document():
    class Project:
        pass
    page = SimpleNamespace(project=Project())
    old = weakref.ref(page.project)
    page._presentation_scopes = {
        ('all', 'original'): ((page.project, (), (), None, None, (), (), False), ('c2',)),
        ('selected', 'translation'): ((page.project, (), (), (), None, (), (), False), ('c3',)),
    }
    SubtitleStudioPage._retire_project_panels(page)
    page.project = Project()
    gc.collect()
    assert old() is None
