"""Stand-in for an agent CLI (Claude Code / Gemini / CodeBuddy) in tests.

FAKE_FLAVOR picks the --help text and reply envelope; FAKE_REPLY picks the
outcome; FAKE_LOG receives one JSON line per run (argv, stdin, cwd listing).
"""
import json
import os
import sys

FLAVOR = os.environ.get('FAKE_FLAVOR', 'claude')
REPLY = os.environ.get('FAKE_REPLY', 'ok')
HELP = {
    'claude': 'Usage: claude [options] [prompt]\n  -p, --print\n  --output-format <format>\n  --json-schema <schema>\n'
              '  --tools <tools...>\n  --disallowedTools <tools...>\n  --strict-mcp-config\n  --model <model>\n',
    'claude-effort': 'Usage: claude [options] [prompt]\n  -p, --print\n  --output-format <format>\n'
                     '  --effort <level>  Effort level for this session (low, medium, high, max)\n  --model <model>\n',
    'gemini': 'Usage: gemini [options]\n  -m, --model\n  -p, --prompt\n  --output-format\n  --approval-mode\n'
              '  -e, --extensions\n',
    'codebuddy-old': 'Usage: codebuddy [options]\n  -p, --print\n  --model <model>\n  --disallowedTools <tools>\n',
}


def main():
    # Agent CLIs (node) read and write UTF-8 on pipes whatever the console code page is.
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    args = sys.argv[1:]
    if args == ['--version']:
        print('9.9.9 (fake)')
        return 0
    if args == ['--help']:
        print(HELP[FLAVOR])
        return 0
    prompt = sys.stdin.buffer.read().decode('utf-8')
    log = os.environ.get('FAKE_LOG')
    if log:
        with open(log, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps({'argv': args, 'stdin': prompt, 'cwd_files': os.listdir('.')},
                                    ensure_ascii=False) + '\n')
    answer = {'ok': True, 'text': '兔白字幕'}
    if REPLY == 'auth':
        if FLAVOR == 'claude':
            print(json.dumps({'type': 'result', 'is_error': True, 'result': 'Invalid API key · Please run /login'}))
        else:
            print('Please set an Auth method in your settings or run gemini to log in.', file=sys.stderr)
        return 1
    if FLAVOR.startswith('claude'):
        payload = {'type': 'result', 'subtype': 'success', 'is_error': False,
                   'result': '好的' if '--json-schema' in args else json.dumps(answer, ensure_ascii=False)}
        if '--json-schema' in args:
            payload['structured_output'] = answer
        print(json.dumps(payload, ensure_ascii=False))
    elif FLAVOR == 'gemini':
        print('Loaded cached credentials.')
        print(json.dumps({'response': '```json\n' + json.dumps(answer, ensure_ascii=False) + '\n```',
                          'stats': {}}, ensure_ascii=False))
    else:
        print(json.dumps(answer, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
