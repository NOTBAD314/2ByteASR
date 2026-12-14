"""The older one-direction translation libraries: strict parsing, and moving them into the shared glossary."""
from __future__ import annotations
import copy
import json
import uuid

from .translation_terms import normalize


def term_key(term):
    return (term['source'], term['target'], tuple(sorted(term['aliases'])), term['context'])


def unique_terms(terms):
    result, seen, duplicates = [], set(), 0
    for term in terms:
        key = term_key(term)
        if key in seen:
            duplicates += 1
        else:
            seen.add(key); result.append(copy.deepcopy(term))
    return result, duplicates


def parse_libraries(text):
    """A file exported by the translation window before 2026-12-12; all of it is valid or nothing is read."""
    from ..subtitle_rules.subtitle_translation import SOURCE_LANGUAGES, TARGETS
    value = json.loads(text)
    libs = value.get('libraries') if isinstance(value, dict) else None
    if not isinstance(libs, list) or not libs:
        raise ValueError('请选择含 libraries 和明确语言方向的翻译词库 JSON；原文校对库不能自动转换。')
    result = []
    for index, raw in enumerate(libs, 1):
        if not isinstance(raw, dict):
            raise ValueError(f'第 {index} 个词库不是有效对象')
        if raw.get('source_language') not in SOURCE_LANGUAGES or raw.get('target_language') not in TARGETS:
            raise ValueError(f'第 {index} 个词库的语言方向无效。')
        terms = raw.get('terms')
        if not isinstance(terms, list):
            raise ValueError(f'第 {index} 个词库缺少 terms 列表')
        for number, term in enumerate(terms, 1):
            if not isinstance(term, dict) or any(not isinstance(term.get(k), str) or not term[k].strip()
                    for k in ('source', 'target')):
                raise ValueError(f'第 {index} 个词库第 {number} 条术语必须同时填写 source / target')
            aliases = term.get('aliases', [])
            if not isinstance(aliases, (str, list)) or isinstance(aliases, list) and any(not isinstance(a, str) for a in aliases):
                raise ValueError(f'第 {index} 个词库第 {number} 条 aliases 无效')
            if not isinstance(term.get('context', ''), str):
                raise ValueError(f'第 {index} 个词库第 {number} 条 context 无效')
        lib = dict(raw, id=uuid.uuid4().hex, name=str(raw.get('name') or '词库'))
        result.append(normalize(dict(libraries=[lib]))['libraries'][0])
    return result


def direction_libraries(policy):
    """The older one-direction libraries a project or the defaults may still carry."""
    return [lib for lib in normalize(policy)['libraries'] if not lib.get('shared_concepts')]


def own_policy(policy):
    """What the project itself stores: shared libraries stay as ids, without the words read from the glossary."""
    return normalize(dict(normalize(policy), libraries=direction_libraries(policy)))


def concepts_from_direction(library):
    """One concept per term. The ids repeat, so moving the same library out of another project adds nothing."""
    from .multilingual_terms import locale, name_record
    source_code, target_code = locale(library['source_language']), locale(library['target_language'])
    result = []
    for term in unique_terms(library['terms'])[0]:
        # An entry that was off or unconfirmed never bound a translation; it does not start to now.
        confirmed = bool(term.get('confirmed', True) and term.get('enabled', True))
        source = name_record(term['source'], confirmed=confirmed, aliases=term['aliases'], user_modified=True)
        target = name_record(term['target'], confirmed=confirmed, aliases=term.get('target_aliases', ()), user_modified=True)
        if source_code == target_code:      # no usable direction was written: keep the words on one name
            names = {target_code: dict(target, aliases=[*target['aliases'], term['source'], *term['aliases']])}
        else:
            names = {source_code: source, target_code: target}
        key = json.dumps([source_code, target_code, *term_key(term)], ensure_ascii=False)
        result.append(dict(id='concept:' + uuid.uuid5(uuid.NAMESPACE_URL, '2byte-direction:' + key).hex, names=names,
                           candidates={}, category='其他', categories=['其他'], description=term['context']))
    return result


def _name_set(concept):
    return frozenset((code, row['name']) for code, row in concept['names'].items())


def settle_direction_libraries(legacy, policy, choice, ids):
    """Return ``policy`` without these older libraries; ``'move'`` first writes their words to the shared glossary.

    A shared library of the same name takes the words, and it is used for translating only if the
    older one was. Names already there are never overwritten.
    """
    from .multilingual_terms import import_concepts, library_entry, read_concepts
    if choice not in ('move', 'drop'):
        raise ValueError('无效的处理方式')
    value = normalize(policy)
    for library in direction_libraries(value):
        if library['id'] not in ids:
            continue
        shared = ''
        if choice == 'move' and library['terms']:
            try:
                identity = legacy.create_learned_content(library['name'])
            except ValueError:      # two libraries already share that name: never guess which one
                identity = legacy.create_learned_content(library['name'], create_new=True)
            known = [_name_set(row) for row in read_concepts(legacy, identity)]
            import_concepts(legacy, identity, [row for row in concepts_from_direction(library)
                                               if not any(_name_set(row) <= names for names in known)])
            shared = library_entry(legacy, identity)[0]
            if library['id'] in value['selected_ids'] and identity not in value['concept_library_ids']:
                value['concept_library_ids'].append(identity)
        for surface, preferred in list(value['preferred_libraries'].items()):
            if preferred == library['id']:
                if shared: value['preferred_libraries'][surface] = 'concept-library:' + shared
                else: del value['preferred_libraries'][surface]
        value['libraries'] = [lib for lib in value['libraries'] if lib['id'] != library['id']]
        value['selected_ids'] = [i for i in value['selected_ids'] if i != library['id']]
    return value
