"""What FireRed's encoder heard in every 40 ms, kept from its pass over the whole recording.

The decoder writes sentences and may leave out a soft word or complete a sentence by habit. The CTC layer
under it scores each frame on its own and is not given the words before. That makes one question cheap for every
sentence of a recording: does the sound explain this line better with its last word or without it?
Nothing is decoded a second time; the scores of the main pass are only read again.

It is still the same recognizer and the same audio, so it counts once, together with FireRed's text.
"""
from __future__ import annotations

import base64
import re
import zlib

VERSION = 'sound-frames-v1'
VERSION_SHIFTED = 'sound-frames-v1s'      # the same layout with a frame length of its own
SHIFT = .04                  # seconds per encoder frame
CHOICES = 10                 # tokens kept per frame
SCALE = 12.                  # cost steps per nat
UNHEARD = 14.                # nats charged for a token outside the kept ones
_HAN = re.compile(r'[㐀-鿿]')
ANY = '\0any'
_MARK = re.compile(r'[^\w]+')           # punctuation only


# ---- worker side -------------------------------------------------------------------------------------------

def pack(scores, tokens, text_of, shift=SHIFT):
    """One window's best tokens per frame as a small JSON value (about 0.6 MB per hour).

    ``shift``: seconds per frame when the model's is not FireRed's 40 ms; older readers ignore windows
    they cannot place, because the version of such a window differs.
    """
    import numpy as np
    known = np.unique(tokens)
    cost = np.minimum(255, np.round(-np.nan_to_num(scores, nan=-99., neginf=-99.)*SCALE)).clip(0).astype(np.uint8)
    index = np.searchsorted(known, tokens).astype('<u2')
    data = zlib.compress(index.tobytes()+cost.tobytes(), 6)
    packed = dict(version=VERSION, frames=int(tokens.shape[0]), choices=int(tokens.shape[1]),
                  blank=int(np.searchsorted(known, 0)) if known[0] == 0 else -1,
                  tokens=[text_of(int(value)) for value in known], data=base64.b64encode(data).decode('ascii'))
    if abs(shift-SHIFT) > 1e-9:
        packed.update(version=VERSION_SHIFTED, shift=float(shift))
    return packed


def capture(model):
    """Keep the frame scores the word times are computed from; returns (take, restore).

    A model without that layer simply keeps nothing.
    """
    network, kept = model.model, {}
    forward = getattr(getattr(network, 'ctc', None), 'forward', None)
    measure = getattr(network, 'get_token_timestamp_torchaudio', None)
    if not callable(forward) or not callable(measure):
        return (lambda order: {}), (lambda: None)

    def scored(encoded):
        output = forward(encoded)
        best = output.float().topk(CHOICES, dim=2)
        kept['best'] = (best.values.cpu().numpy(), best.indices.cpu().numpy())
        return output

    def measured(encoded, lengths, hypotheses):
        kept['lengths'] = [int(value) for value in lengths.tolist()]
        return measure(encoded, lengths, hypotheses)

    def take(order):
        """{utterance id: packed window} of the batch just decoded; ``order`` as the decoder saw it."""
        best, lengths = kept.pop('best', None), kept.pop('lengths', None)
        if not order or best is None or len(lengths or ()) != len(order) or len(best[0]) != len(order):
            return {}
        scores, tokens = best
        text = lambda value: '' if not value else str(model.tokenizer.detokenize([value], '', False))
        return {str(name): pack(scores[i, :lengths[i]], tokens[i, :lengths[i]], text)
                for i, name in enumerate(order) if lengths[i]}

    def restore():
        network.ctc.forward, network.get_token_timestamp_torchaudio = forward, measure

    network.ctc.forward, network.get_token_timestamp_torchaudio = scored, measured
    return take, restore


# ---- application side --------------------------------------------------------------------------------------

class SoundFrames:
    """Frame scores of a recording, read by syllable. Windows overlap; each is asked on its own."""

    def __init__(self, windows, sound):
        import numpy as np
        self.sound, self.windows = sound, []
        for offset, duration, row in windows:
            if not isinstance(row, dict) or row.get('version') not in (VERSION, VERSION_SHIFTED):
                continue
            shift = float(row.get('shift') or SHIFT) if row['version'] == VERSION_SHIFTED else SHIFT
            frames, choices = int(row['frames']), int(row['choices'])
            raw = zlib.decompress(base64.b64decode(row['data']))
            if len(raw) != frames*choices*3 or frames < 5:
                continue
            index = np.frombuffer(raw, '<u2', frames*choices).reshape(frames, choices)
            cost = np.frombuffer(raw, np.uint8, frames*choices, frames*choices*2).reshape(frames, choices)
            heard, quiet = {}, [int(row['blank'])]
            for number, text in enumerate(row['tokens']):
                name = self._name(text)
                if name:
                    heard.setdefault(name, []).append(number)
                elif _MARK.fullmatch(str(text or '').strip('▁ ')):
                    quiet.append(number)            # SenseVoice writes ，。 into a pause: that is silence, not a sound
            self.windows.append((float(offset), float(offset)+min(float(duration), frames*shift), index,
                                 np.exp(-cost.astype(np.float32)/SCALE), heard, np.asarray(quiet), shift))

    def _name(self, text):
        text = str(text or '').strip('▁ ').lower()
        return self.sound(text) if text and not text.startswith('<') and not _MARK.fullmatch(text) else ''

    def __bool__(self):
        return bool(self.windows)

    @property
    def begin(self):
        return min((window[0] for window in self.windows), default=0.)

    @property
    def end(self):
        return max((window[1] for window in self.windows), default=0.)

    def covering(self, low, high):
        """Windows that hold the whole range with a little room; the first and last frames know less."""
        inside = [w for w in self.windows if w[0] <= max(0., low) and high <= w[1]]
        return inside

    def _scores(self, window, first, last, names):
        """log probability per frame of each name; ``ANY`` is every sound together, '' the blank."""
        import numpy as np
        index, value = window[2][first:last], window[3][first:last]
        blank = np.isin(index, window[5])
        columns = []
        for name in names:
            if name == '':
                chosen = blank
            elif name == ANY:
                chosen = ~blank
            else:
                chosen = np.isin(index, window[4].get(name, ()))
            columns.append(np.log(np.maximum((value*chosen).sum(axis=1), np.exp(-UNHEARD))))
        return np.stack(columns, axis=1)

    def best(self, name, low, high):
        """Highest probability of one sound between two times, over all windows."""
        import numpy as np
        found = 0.
        for window in self.windows:
            if window[0] < high and low < window[1]:
                first = max(0, int((low-window[0])/window[6]))
                last = min(len(window[2]), int((high-window[0])/window[6])+1)
                if last > first:
                    found = max(found, float(np.exp(self._scores(window, first, last, [name])).max()))
        return found

    def path(self, window, low, high, names):
        """(score, frames): the best way to read ``names`` in order between two times.

        Anything may be said before the first and after the last of them.
        """
        import numpy as np
        shift = window[6]
        first = max(0, int((low-window[0])/shift))
        last = min(len(window[2]), int((high-window[0])/shift)+1)
        length, count = last-first, len(names)
        if length < count*2 or not count:
            return None
        unique = list(dict.fromkeys(names))
        scores = self._scores(window, first, last, [''] + unique)
        free = np.log(np.maximum(window[3][first:last].max(axis=1), 1e-6))
        # states: free, n1, blank, n2, blank ... n_k, free
        columns = [free]
        for number, name in enumerate(names):
            columns += [scores[:, 1+unique.index(name)], scores[:, 0] if number < count-1 else free]
        emit = np.stack(columns, axis=1)
        states = emit.shape[1]
        total = np.full(states, -np.inf)
        total[0], total[1] = emit[0, 0], emit[0, 1]
        back = np.zeros((length, states), np.int8)
        jump = np.zeros(states, bool)      # from one name straight to the next when they differ
        for number in range(1, count):
            jump[1+2*number] = names[number] != names[number-1]
        for t in range(1, length):
            stay, step = total, np.concatenate(([-np.inf], total[:-1]))
            over = np.where(jump, np.concatenate(([-np.inf, -np.inf], total[:-2])), -np.inf)
            ways = np.stack((stay, step, over))
            back[t] = ways.argmax(axis=0)
            total = ways.max(axis=0)+emit[t]
        end = states-1 if total[-1] >= total[-2] else states-2
        score, state, spans = float(total[end]), end, [None]*count
        for t in range(length-1, -1, -1):
            if state % 2:
                number = state//2
                spans[number] = (t, spans[number][1] if spans[number] else t)
            state -= int(back[t, state])
        best = np.exp(scores)
        return score, [None if span is None else dict(
            start=window[0]+(first+span[0])*shift, end=window[0]+(first+span[1]+1)*shift,
            heard=float(best[span[0]:span[1]+1, 1+unique.index(names[number])].max()))
            for number, span in enumerate(spans)]


    def weigh(self, before, word, after, left, right):
        """Does the sound between two times explain ``before word after`` better than ``before after``?

        ``gain``   log-likelihood gained by the word (below zero: the line reads better without it);
        ``other``  the same for any other sound in its place: about zero when nothing at all was said there;
        ``start``, ``end``  where the word fits best; ``before_end``, ``after_start``  the neighbours without it;
        ``known_before``, ``known_after``  how surely the neighbours themselves were heard;
        ``heard_before``, ``heard_after``  the same for every syllable given on each side.
        None when no window holds the passage.
        """
        best = None
        for window in self.covering(left, right):
            plain = self.path(window, left, right, [*before, *after])
            told = self.path(window, left, right, [*before, *word, *after])
            other = self.path(window, left, right, [*before, ANY, *after])
            if plain is None or told is None or other is None:
                continue
            spans = told[1][len(before):len(before)+len(word)]
            row = dict(gain=round(told[0]-plain[0], 2), other=round(other[0]-plain[0], 2),
                       heard=round(min(1., *(x['heard'] for x in spans), 1.), 4),
                       start=round(spans[0]['start'], 2), end=round(spans[-1]['end'], 2),
                       before_end=round(plain[1][len(before)-1]['end'], 2) if before else None,
                       after_start=round(plain[1][len(before)]['start'], 2) if after else None,
                       known_before=round(min(1., plain[1][len(before)-1]['heard']), 2) if before else 0.,
                       known_after=round(min(1., plain[1][len(before)]['heard']), 2) if after else 0.,
                       heard_before=[round(min(1., x['heard']), 2) for x in plain[1][:len(before)]],
                       heard_after=[round(min(1., x['heard']), 2) for x in plain[1][len(before):]])
            if best is None or row['gain'] > best['gain']:      # two windows heard it: the kinder answer counts
                best = row
        return best


def frames_of(result, sound):
    """The frame scores kept in a FireRed result, or an empty object for an older one."""
    metadata = result.get('metadata') if isinstance(result, dict) else None
    rows = [row for row in (metadata or {}).get('sound_frames') or () if isinstance(row, dict)]
    return SoundFrames([(row.get('offset') or 0., row.get('duration') or 0., row) for row in rows], sound)
