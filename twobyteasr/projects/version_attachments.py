"""Estimate the separate clip files which a recovery copy can actually bring along."""


def copy_bytes(data, target):
    from .studio_project import _named_documents, _journal_in, _document_folders_exist
    from ..storage.project_folder import project_folder_for

    named = _named_documents(data)
    journal = _journal_in(data)
    folder = project_folder_for(target)
    files = set()

    def wants(kind):
        return kind in named or (journal and _document_folders_exist(kind, target))

    if wants('code'):
        from ..playback import code_store as code
        pages, films = code._named(data, journal)
        files.update((code.library() / f'{sha}.html', folder / code.FOLDER / f'{sha}.html') for sha in pages)
        for key in films:
            if source := code.film(key):
                files.add((source, folder / code.FOLDER / f'{key}.mkv'))
    if wants('paint'):
        from ..playback import paint_store as paint
        root = paint.library_root()
        for sha in paint.referenced(data) | paint._history(journal, [root]):
            try:
                files.update((root / name, folder / paint.PROJECT_FOLDER / name) for name in paint.files_of(sha))
            except (OSError, ValueError, KeyError, TypeError, paint.PaintStoreError):
                # The save code reports unavailable drawings. They require no new space.
                continue
    if wants('puppet'):
        from ..puppet import project_io, store
        root = store.library_root()
        dest = folder / store.PROJECT_FOLDER
        for sha in project_io.referenced_docs(data) | project_io._history_docs(journal):
            try:
                doc = store.get_document(sha)
                files.add((store._doc_file(root, sha), store._doc_file(dest, sha)))
                for texture in doc['textures']:
                    key = texture['sha256']
                    files.add((store._texture_file(root, key), store._texture_file(dest, key)))
            except (OSError, ValueError, store.PuppetStoreError):
                continue
    total = 0
    for source, destination in files:
        if source.is_file():
            size = source.stat().st_size
            if not destination.is_file() or destination.stat().st_size != size:
                total += size
    return total
