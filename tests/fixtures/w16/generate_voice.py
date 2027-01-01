"""Generate the *artificial* voice control from design parameters. Never read a voice recording."""
from pathlib import Path
import json

import numpy as np

ROOT = Path(__file__).resolve().parent
SEED = 20270116


def unit(x):
    return x / np.linalg.norm(x)


def generate():
    rng = np.random.default_rng(SEED)
    directions = np.stack([unit(rng.normal(size=32)) for _ in range(4)])

    def sample(k, weight):
        v = directions[k]
        noise = rng.normal(size=32)
        other = unit(noise - v.dot(noise) * v)
        return weight * v + np.sqrt(1 - weight*weight) * other

    unknown = [unit(rng.normal(size=32)) for _ in range(1536)]
    # More difficult neighbours. No clipping at the classifier threshold.
    unknown += [sample(i % 4, rng.beta(4, 3)) for i in range(512)]
    dialogue = [
        ['冰冻到我了，help！', 'One second，我来。'],
        ['Boss 转身了，快躲。', 'Go left! 左边！'],
        ['三、二、一，push。', 'Wait, no shield.'],
        ['这个宝箱留给你。', 'Thanks, I need a key.'],
        ['别开门，hold on！', 'I can hear 两个人。'],
        ['我先放一个大。', 'OK, watch out.'],
        ['这波能打吗？', 'No, back off!'],
        ['到港口集合，now！', 'Wait, I got the sword.'],
        ['我在治疗，别动。', 'Copy. 有烟雾。'],
        ['快点，过桥！', 'There is a trap.'],
        ['我看不到你了。', 'Behind the tree.'],
        ['药水给了射手。', 'Great，继续走。'],
    ]
    probes, observations, answers = [], [], {}
    for n in range(96):
        two = [2*(n % 2), 2*(n % 2)+1]
        expected = two[::-1] if rng.random() < .35 else two
        spans = [(0, 2450), (rng.integers(400, 1400).item(), 3000)]
        for lane, truth in enumerate(expected):
            row = f'V{n:03d}-{lane}'
            profile = truth if rng.random() > .08 else 2*(n % 2) + 1 - truth % 2
            if profile != truth:
                strength = rng.uniform(.70, .96)
            else:
                strength = rng.uniform(.64,.90) if rng.random() < .15 else rng.uniform(.90,.999)
            probes.append(sample(profile, strength))
            observations.append(dict(id=row, text=dialogue[n % len(dialogue)][lane], interval=spans[lane],
                                     local_label=f'S{lane}', prior_key=f'cast-{two[lane]}'))
            answers[row] = f'cast-{truth}'
    for name, value in [('profiles',directions),('voice-probes',probes),('strangers',unknown)]:
        np.save(ROOT / (name+'.npy'), np.array(value,dtype='<f4'), allow_pickle=False)
    for name, value in [('voice-observations',observations),('voice-answers',answers)]:
        (ROOT/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8',newline='\n')


if __name__ == '__main__':
    generate()
