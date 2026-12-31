"""Qt reads immutable published rows. Rust returns membership, never another document."""
from __future__ import annotations

from bisect import bisect_right
from collections import OrderedDict
from functools import lru_cache
from itertools import groupby, islice
from weakref import ref
import os
import sys

from ..projects.document_read import published_root
from ..timeline.caption_revision import TimelineRowNumbers
from .published_caption_edit import TableRows, install_table_root, _covers_fields, _native_ripple_row

PAGE = 32768
BLOCK = 256
PREFIX = {'~': 'bilingual', '@': 'speaker', '原:': 'original', '译:': 'translation',
          '譯:': 'translation', '跨:': 'pair'}


def parse(query, layer):
    text = query.strip()
    for prefix, mode in PREFIX.items():
        if text.startswith(prefix) and text[len(prefix):].strip():
            return mode, text[len(prefix):].strip(), True
    return layer, text.casefold(), False


@lru_cache(maxsize=1)
def _mapping():
    if sys.platform != 'win32':
        return {}
    import ctypes
    chars = ''.join(map(chr, range(0x3400, 0xa000))) + ''.join(map(chr, range(0xf900, 0xfb00)))
    dest = ctypes.create_unicode_buffer(len(chars))
    count = ctypes.windll.kernel32.LCMapStringW(0x0804, 0x02000000, chars, len(chars), dest, len(chars))
    return str.maketrans(chars, dest[:]) if count == len(chars) else {}


def _fold(s):
    import string
    marks = string.punctuation + '。，！？、；：「」『』【】（）《》“”‘’…—·'
    return ''.join(c for c in s.lower().replace('ß','ss').replace('ς','σ').translate(_mapping())
                   if not c.isspace() and c not in marks)


def advanced(model, cue):
    """None means keep the original styled literal search, including its spaces."""
    layer, term, smart = parse(model.query, model.text_layer)
    if not smart:
        return None
    from .studio_cue_table import _speaker_name, cue_translation_text
    if layer == 'pair':
        root = published_root(model.project)
        if root is not None:
            tree = root.tree
            i = tree.row_number(cue.id)
            following = tree.at_rank(i+1) if i+1 < len(tree) else None
        else:
            from ..timeline.studio_edit_sequence import projected_cues
            rows = iter(projected_cues(model.project, domain='timeline'))
            next((c for c in rows if c.id == cue.id), None)
            following = next(rows, None)
        return following is not None and any(cue.text.endswith(term[:k]) and following.text.startswith(term[k:])
                                             for k in range(1, len(term)))
    fields = []
    if layer in ('original','bilingual'):
        fields.append(cue.text)
    if layer in ('translation','bilingual'):
        fields.append(cue_translation_text(model.project, cue))
    if layer in ('speaker','bilingual'):
        fields.extend((cue.speaker_id, _speaker_name(model.project, cue.speaker_id)))
    terms = [t for t in map(_fold,term.split()) if t]
    values = list(map(_fold,fields))
    return bool(terms) and all(any(t in value for value in values) for t in terms)


class RankMask:
    """Immutable chronological subsequence. One bit per source rank and one count per block."""
    neighbour = None

    def __init__(self, tree, bits):
        self.source = tree
        self.bits = bits
        raw = bits.to_bytes((len(tree)+7)//8,'little')
        width = BLOCK//8
        self.blocks = tuple(int.from_bytes(raw[i:i+width],'little') for i in range(0,len(raw),width))
        self.prefix = [0]
        for word in self.blocks:
            self.prefix.append(self.prefix[-1]+word.bit_count())

    def __len__(self):
        return self.prefix[-1]

    def unchanged_membership(self, previous, ids):
        """Can Qt retain all its row identities after this local field edit?

        A pair query depends on the NEXT caption. The changed IDs can
        themselves all be absent from the results while two hits trade places.
        """
        if not isinstance(previous, RankMask) or previous.bits != self.bits:
            return False
        old = previous.source
        if old is self.source:
            return True
        if len(old) != len(self.source) or len(ids) > 64:
            return False
        try:
            return all(old.row_number(key) == self.source.row_number(key) for key in ids)
        except KeyError:
            return False

    def before(self, n):
        block, slot = divmod(n,BLOCK)
        return self.prefix[block] + ((self.blocks[block] & ((1<<slot)-1)).bit_count() if slot else 0)

    def starts_before(self, time):
        return self.before(self.source.starts_before(time))

    def row_number(self, key):
        i = self.source.row_number(key)
        if not (self.blocks[i//BLOCK] >> (i%BLOCK)) & 1:
            raise KeyError(key)
        return self.before(i)

    def get_by_id(self, key):
        try:
            self.row_number(key)
        except KeyError:
            return None
        return self.source.get_by_id(key)

    def ranks(self, first):
        block = bisect_right(self.prefix, first)-1
        while block < len(self.blocks):
            bits = self.blocks[block]
            skip = max(0, first-self.prefix[block])
            if bits.bit_count() == BLOCK:
                yield from range(block*BLOCK+skip,(block+1)*BLOCK)
            else:
                while skip:
                    bits &= bits-1
                    skip -= 1
                while bits:
                    yield block*BLOCK+(bits & -bits).bit_length()-1
                    bits &= bits-1
            block += 1

    def at_rank(self, i):
        if not 0 <= i < len(self):
            raise IndexError(i)
        return self.source.at_rank(next(self.ranks(i)))

    def page_records(self, start, size):
        return self.records_for_ranks(self.source, islice(self.ranks(start), size))

    @staticmethod
    def records_for_ranks(source, ranks):
        """Use the same chronological walk for table pages and short refinements."""
        stream = getattr(source, "from_rank", None)
        if stream is None or os.getenv("TWOBYTE_QUERY_RUNS", os.getenv("TWOBYTE_SUBTITLE_INDEX")) != "1":
            yield from (source.at_rank(i) for i in ranks)
            return
        # Consecutive hits form a run when rank - result position is
        # constant. Walk it in time order, never through a gap in the hits.
        for _, run in groupby(enumerate(ranks), key=lambda item: item[1] - item[0]):
            _, first = next(run)
            if next(run, None) is None:
                yield source.at_rank(first)
                continue
            rows = stream(first)
            yield next(rows)
            yield next(rows)
            for _ in run:
                yield next(rows)

    def __iter__(self):
        return self.page_records(0,len(self))

    def query_range(self, a, b):
        return (c for c in self if c.start_ms < b and c.end_ms > a)


def _match(model, root, row):
    return row.id == model.review_anchor_id or model.matches_query(row)


def _assign(bits, i, value):
    return bits | (1<<i) if value else bits & ~(1<<i)


def _reference(obj):
    # Production clients and roots can expire. Test doubles and some adapters
    # do not support weak references; only the current binding is retained.
    try:
        return ref(obj)
    except TypeError:
        return lambda: obj


def _active_query(model, project, root, query, scope=None):
    return (model.project is project and published_root(project) is root
            and getattr(model, "scope_ids", None) is scope
            and getattr(model, "filter_status", "all") == "all"
            and (model.query, model.text_layer, model.review_anchor_id) == query
            and getattr(project, "render_settings", {}).get("_cue_domain", "timeline") == "timeline")


def _verified_subset(cache, key):
    """A longer literal can only remove matches in the same display field."""
    layer, text, smart, anchor = key
    if smart or os.getenv("TWOBYTE_QUERY_REFINE", os.getenv("TWOBYTE_SUBTITLE_INDEX")) != "1":
        return None
    best, maximum = None, 32
    for (prior_layer, prior_text, prior_smart, prior_anchor), bits in cache.items():
        if not prior_smart and prior_layer == layer and prior_anchor == anchor and prior_text in text:
            count = bits.bit_count()
            if count <= maximum:
                best, maximum = bits, count - 1
    return best


def _scan(model,root, *, scope=None):
    from ..projects.unified_document import attached
    from ..subtitle_rules.punctuation_style import project_mode, MODE_ORIGINAL, math_enabled
    from .studio_cue_table import _speaker_name
    project = model.project
    owner = attached(project)
    if (owner is None or owner.broken or owner._suspect or published_root(project) is not root
            or project.render_settings.get('_cue_domain') != 'timeline'):
        return None
    layer,text,smart = parse(model.query,model.text_layer)
    if not smart and (project_mode(project)!=MODE_ORIGINAL or math_enabled(project)):
        return None
    if not text or len(text.encode('utf8'))>4096:
        return None
    client, head = owner.client, owner.head
    revision = client.revision
    epoch = getattr(client, 'query_epoch', 0)
    if getattr(client, 'lost', False):
        return None
    query = (model.query,model.text_layer,model.review_anchor_id)
    def live():
        return (_active_query(model, project, root, query, scope) and attached(project) is owner
                and owner.client is client and client.revision == revision and owner.head == head
                and getattr(client, "query_epoch", 0) == epoch and not getattr(client, "lost", False)
                and not owner.broken and not owner._suspect)

    def display_fields():
        names = {speaker.id: _speaker_name(project, speaker.id) for speaker in project.speakers}
        imported = {}
        if layer == 'translation' and not smart:
            from ..projects.document_read import read_fields
            meta = read_fields(project, 'generation_metadata') or {}
            imported = dict.fromkeys((meta.get('subtitle_imports') or {}).get('tracks') or {}, True)
        return names, imported

    names, imported = display_fields()
    if not live():
        return None
    total = len(root.tree)
    # Keep only compact, verified membership, never project rows or GUI objects.
    signature = (revision, head, epoch, total, tuple(names.items()), tuple(imported))
    binding = project, owner, client, root
    held = getattr(model, '_query_binding', ())
    if (getattr(model, '_query_signature', None) != signature or len(held) != len(binding)
            or any(previous() is not live for previous, live in zip(held, binding))):
        model._query_binding = tuple(map(_reference, binding))
        model._query_signature = signature
        model._query_results = OrderedDict()
    cache = model._query_results
    key = (layer, text, smart, model.review_anchor_id)
    if key in cache:
        cache.move_to_end(key)
        return RankMask(root.tree, cache[key])

    def display_is_current():
        return (live() and display_fields() == (names, imported)
                and (smart or (project_mode(project) == MODE_ORIGINAL and not math_enabled(project)))
                and live())

    remaining = _verified_subset(cache, key)
    if remaining is not None:
        # Only worker-confirmed masks without display exceptions enter cache.
        # Check each surviving candidate against the genuine Qt predicate.
        # Never cache these local decisions or refer to a previous revision.
        ranks = []  # at most 32 verified positions, without a second prefix table
        while remaining:
            flag = remaining & -remaining
            ranks.append(flag.bit_length() - 1)
            remaining ^= flag
        bits = 0
        for rank, row in zip(ranks, RankMask.records_for_ranks(root.tree, ranks), strict=True):
            if _match(model, root, row):
                bits |= 1 << rank
            if not live():
                return None
        return RankMask(root.tree, bits) if display_is_current() else None

    raw = bytearray()
    reusable = True
    for start in range(0,total,PAGE):
        try:
            reply = client.request('studio_list_query',within=0.8,head=head,offset=start,layer=layer,
                                   text=text,smart=smart,only=smart and layer in ('original','translation'),names=names,
                                   imported=imported,literal_display=not smart)
        except (RuntimeError,TimeoutError):
            return None   # Previous worker, busy writer or incompatible projection.
        size = min(PAGE,total-start)
        if not isinstance(reply, dict) or not live():
            return None
        if (any(type(reply.get(k)) is not int for k in ('revision','total','offset','size'))
                or (reply['revision'],reply.get('head'),reply['total'],reply['offset'],reply['size'])
                != (revision,head,total,start,size)):
            return None
        if not smart and ' ' in text and reply.get('literal_display') is not True:
            return None  # Previous workers did not search across display fields.
        encoded, verify = reply.get('bits'), reply.get('verify')
        if (not isinstance(encoded,str) or len(encoded)!=2*((size+7)//8)
                or not isinstance(verify,list) or len(verify)>size):
            return None
        try:
            block = bytearray.fromhex(encoded)
        except ValueError:
            return None
        if len(block)!=(size+7)//8 or (size%8 and block[-1]>>(size%8)):
            return None
        reusable = reusable and not verify
        for slot in verify:
            if type(slot) is not int or not 0 <= slot < size:
                return None
            row = root.tree.at_rank(start+slot)
            mask = 1<<(slot%8)
            if _match(model,root,row):
                block[slot//8] |= mask
            else:
                block[slot//8] &= ~mask
        # Checking a styled field can re-enter Studio. In particular the
        # final page has no subsequent IPC to notice an intervening restore.
        if verify and not live():
            return None
        raw.extend(block)
    if not display_is_current():
        return None
    bits = int.from_bytes(raw,'little')
    if model.review_anchor_id and root.tree.get_by_id(model.review_anchor_id) is not None:
        bits |= 1<<root.tree.row_number(model.review_anchor_id)
    if reusable and len(raw) <= 256 * 1024:
        cache[key] = bits
        while len(cache) > 8 or len(cache) * len(raw) > 256 * 1024:
            cache.popitem(last=False)
    return RankMask(root.tree,bits)


def translated_rows(before, root, ids):
    """A source translation can also be displayed by its derived captions.

    Use the existing ID projection only for a real translation change in a
    document containing derived IDs. Never cache translated text independently.
    """
    if before is None or before is root or not hasattr(root, "translation_at"):
        return ids
    sources = {k for k in ids if '#' not in k and (
        before.translation_at(k) != root.translation_at(k)
        or before.translation_at(k, record=True) != root.translation_at(k, record=True))}
    if not sources or not root._derived():
        return ids
    return set(ids).union(key for key, _ in root.identities()
                          if '#' in key and key.partition('#')[0] in sources)


class _ReviewMembership:
    """One immutable ID scope, projected onto exactly one chronological tree."""
    def __init__(self, scope, source):
        self.scope = scope
        self.source = _reference(source)
        self.members = frozenset(scope)
        raw = bytearray((len(source) + 7) // 8)
        # Small reviews touch only their own IDs. For dense scopes walk once
        # instead of resolving every ID against each speaker lane.
        if len(scope) * 16 < len(source):
            for key in scope:
                try:
                    rank = source.row_number(key)
                except KeyError:
                    continue
                raw[rank // 8] |= 1 << (rank % 8)
        else:
            for rank, row in enumerate(source.query_range(float("-inf"), float("inf"))):
                if row.id in self.members:
                    raw[rank // 8] |= 1 << (rank % 8)
        self.bits = int.from_bytes(raw, "little")


def _visible_mask(model, root):
    """Intersect *after* validation so cached worker replies stay scope-independent."""
    scope = getattr(model, "scope_ids", None)
    if scope is None:
        result = _scan(model, root)
        return _local_mask(model, root) if result is None else result
    if not isinstance(scope, tuple):
        return None
    result = _scan(model, root, scope=scope)
    if result is None or model.scope_ids is not scope:
        return None  # keep the existing scoped Python fallback
    source = root.tree
    cached = getattr(model, "_review_membership", None)
    if cached is None or cached.scope is not scope or cached.source() is not source:
        cached = model._review_membership = _ReviewMembership(scope, source)
    bits = result.bits & cached.bits
    return result if bits == result.bits else RankMask(source, bits)


class QueryRoot:
    """Consume published changes only. Unknown ancestry requires another checked query."""
    def __init__(self, root, tree, model=None):
        self.root, self.tree = root, tree
        self._scope = getattr(model, "scope_ids", None)
        self._members = model._review_membership.members if self._scope is not None else None
        self._binding = None if model is None else (
            _reference(model.project), model.query, model.text_layer)

    def _live(self, model, root):
        if self._binding is None:
            return True  # detached projection without a Qt owner
        project, query, layer = self._binding
        owner = project()
        return (model._filtered_root is self and owner is not None
                and getattr(model._view_cues, "tree", None) is self.tree
                and _active_query(model, owner, root, (query, layer, model.review_anchor_id), self._scope))

    def covers_fields(self, root, keys):
        return self._binding is None or _covers_fields(self.root, root, keys)

    def rescan(self, model, root):
        if not self._live(model, root):
            return None
        prior, anchor = self.tree, model.review_anchor_id
        fresh = _visible_mask(model, root)
        if (fresh is None or prior is not self.tree or anchor != model.review_anchor_id
                or not self._live(model, root)):
            return None
        self.root, self.tree = root, fresh
        return fresh

    def _update(self,model,root,keys,bits):
        prior, anchor = self.tree, model.review_anchor_id
        for key in keys:
            if self._members is not None and key not in self._members:
                continue
            row=root.tree.get_by_id(key)
            if row is not None:
                bits=_assign(bits,root.tree.row_number(key),_match(model,root,row))
        if prior is not self.tree or anchor != model.review_anchor_id or not self._live(model, root):
            return None
        self.root,self.tree=root,RankMask(root.tree,bits)
        return self.tree

    def reclassify(self,model,root,keys):
        if root is not self.root:
            return
        # Splitting or discarding a review part replaces the scope tuple.
        # Rebuild the current view before checking its old scope binding.
        if self._scope is not getattr(model, "scope_ids", None):
            if model._filtered_root is self and published_root(model.project) is root:
                model.refresh()
            return
        if not self._live(model, root):
            return
        if parse(model.query,model.text_layer)[0]=='pair':
            model.refresh()
            return
        # install_table_root invokes move_fields once, checking the active
        # binding after evaluating the display predicate.
        install_table_root(model,root,ids=keys)

    def move_fields(self,model,root,ids):
        if not self._live(model, root):
            return None
        if parse(model.query,model.text_layer)[0]=='pair':
            ids=set(ids)
            for key in tuple(ids):
                if root.tree.get_by_id(key) is not None:
                    row=root.tree.row_number(key)
                    if row:
                        ids.add(root.tree.at_rank(row-1).id)
        if (len(ids)<=64 and len(self.root.tree)==len(root.tree)
                and all(root.tree.get_by_id(k) is not None and self.root.tree.get_by_id(k) is not None
                        and root.tree.row_number(k)==self.root.tree.row_number(k) for k in ids)):
            return self._update(model,root,ids,self.tree.bits)
        return self.move(model,root)

    def move(self,model,root):
        if not self._live(model, root):
            return None
        if root is self.root:
            return self.tree
        old=self.root.tree
        if (getattr(root,'native_previous_tree_id',None)==id(old)
                and parse(model.query,model.text_layer)[0]!='pair'):
            if (not root.native_translate and not root.native_removed and not root.native_inserted
                    and all(old.row_number(k)==root.tree.row_number(k) for k in root.native_modified)):
                return self._update(model,root,root.native_modified,self.tree.bits)
            first=_native_ripple_row(old,root)
            if first is not None:
                bits=self.tree.bits
                tail=bits>>(first+len(root.native_removed))
                bits=(bits & ((1<<first)-1)) | (tail<<(first+len(root.native_inserted)))
                return self._update(model,root,root.native_inserted,bits)
        return self.rescan(model, root)


def _local_mask(model,root):
    # A refused or incompatible reader must not force a second tree full of
    # editable captions. Stream the same displayed predicate on the live root.
    project=model.project
    state=(model.query,model.text_layer,model.review_anchor_id)
    if not _active_query(model, project, root, state) or not model.query.strip():
        return None
    raw=bytearray((len(root.tree)+7)//8)
    for i,row in enumerate(root.tree.query_range(float('-inf'),float('inf'))):
        if _match(model,root,row):
            raw[i//8] |= 1 << (i%8)
    if not _active_query(model, project, root, state):
        return None
    return RankMask(root.tree,int.from_bytes(raw,'little'))


def install_query(model,root):
    if os.getenv('TWOBYTE_LIST_QUERY') == '0':
        return False
    if (model.filter_status!='all' or not model.query.strip()
            or published_root(model.project) is not root):
        return False
    tree=_visible_mask(model,root)
    if tree is None:
        return False
    model._filtered_root=QueryRoot(root,tree,model)
    model._view_cues,model._rows,model._cue_row_lookup=TableRows(tree),range(len(tree)),TimelineRowNumbers(tree)
    return True
