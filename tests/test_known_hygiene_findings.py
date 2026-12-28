"""CI compares the release hygiene check with a list of known findings: scripts/check_release_hygiene.py --known."""
from pathlib import Path

import pytest

from scripts import check_release_hygiene as hygiene

ROOT = Path(__file__).resolve().parents[1]
# Put together here, so that the check does not find them in this file.
KEY, OTHER_KEY = 'sk-' + 'a' * 30, 'sk-' + 'b' * 30
HOME, OTHER_HOME = 'C:' + '\\Users\\someone\\', 'C:' + '\\Users\\another\\'


@pytest.fixture
def check(tmp_path, monkeypatch, capsys):
    """Run the check on some files, with or without a list; gives the exit code and what was printed."""
    root = tmp_path / 'tree'
    root.mkdir()
    for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md'):
        (root / name).write_text('x', 'utf8')
    monkeypatch.setattr(hygiene, 'ROOT', root)
    monkeypatch.setattr(hygiene, 'public_files', lambda: [path for path in root.rglob('*') if path.is_file()])

    def run(files, known=None):
        for name, content in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(content.encode('utf8'))
        arguments = []
        if known is not None:
            (tmp_path / 'known.txt').write_text('# a cause\n\n' + '\n'.join(known), 'utf8')
            arguments = ['--known', str(tmp_path / 'known.txt')]
        return hygiene.main(arguments), capsys.readouterr().out
    return run


def entries(text):
    return [line[2:] for line in text.splitlines() if line.startswith('- ')]


FILES = {'a.py': f'one\nkey = "{KEY}"\n', 'b.md': HOME, 'sound.wav': 'recording', 'reports/c.txt': 'x'}


@pytest.fixture
def known(check):
    """The entries that the check itself prints for FILES."""
    return entries(check(FILES, [])[1])


def test_listed_findings_do_not_count(check, known):
    assert len(known) == 4
    code, text = check(FILES, known)
    assert code == 0 and not entries(text)


def test_without_the_list_every_finding_counts_as_before(check, known):
    code, text = check(FILES)
    assert code == 1
    assert text.splitlines() == ['[发布检查失败]', '- 不应发布的大文件类型：sound.wav', '- 不应发布的路径：reports/c.txt',
                                 '- 疑似本机用户绝对路径：b.md', '- 疑似真实密钥：a.py']


@pytest.mark.parametrize('name, content, finding', [
    ('new.py', KEY, '疑似真实密钥：new.py'),
    ('a.py', f'{KEY}\n{OTHER_KEY}', '疑似真实密钥：a.py'),
    ('b.md', f'{HOME}\n{OTHER_HOME}', '疑似本机用户绝对路径：b.md'),
    ('sound.wav', 'another recording', '不应发布的大文件类型：sound.wav'),
    ('reports/d.txt', 'x', '不应发布的路径：reports/d.txt'),
])
def test_a_finding_that_is_not_listed_counts_also_in_a_listed_file(check, known, name, content, finding):
    code, text = check({**FILES, name: content}, known)
    assert code == 1
    assert entries(text.split('[清单已过时]')[0])[0].split(' | ')[0] == finding and '1 项新增' in text


def test_a_new_finding_names_its_line_and_never_shows_the_text(check, known):
    code, text = check({**FILES, 'a.py': f'{KEY}\n\n{OTHER_KEY}', 'b.md': f'{HOME}\n{OTHER_HOME}'}, known)
    assert code == 1 and '第 3 行' in text and '第 2 行' in text
    assert not any(secret in text for secret in (KEY, OTHER_KEY, HOME, OTHER_HOME, 'another'))


def test_an_entry_that_is_gone_is_named_and_does_not_count(check, known):
    code, text = check({**FILES, 'a.py': 'no key'}, known)
    gone, = entries(text)
    assert code == 0 and gone.startswith('疑似真实密钥：a.py | ') and '[清单已过时]' in text


def test_a_list_that_is_missing_is_an_error(check, tmp_path):
    with pytest.raises(FileNotFoundError):
        hygiene.main(['--known', str(tmp_path / 'no-such-list.txt')])


def test_the_list_that_ci_uses_shows_no_key_and_no_user_path():
    text = (ROOT / 'tests/known_hygiene_findings.txt').read_text('utf8')
    assert not hygiene.occurrences(hygiene.SECRET_PATTERNS + hygiene.PRIVATE_PATH_PATTERNS, text)
