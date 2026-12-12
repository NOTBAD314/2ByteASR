import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

// The engine's output must be byte-identical on every machine, so engine code may not read clocks or
// random sources, and may only use the Math functions whose results IEEE 754 fixes exactly.
// Transcendental functions (Math.sin, Math.exp, ...) and ** are implementation-approximated in
// JavaScript and differ between platforms; engine/det.ts provides sin and cos instead.
const ALLOWED_MATH = new Set(['sqrt', 'floor', 'ceil', 'round', 'abs', 'min', 'max', 'trunc', 'fround', 'imul', 'sign']);
const ENGINE = fileURLToPath(new URL('../engine/', import.meta.url));

// Words after which a '/' starts a regular expression rather than a division.
const REGEX_AFTER_WORDS = new Set(['return', 'typeof', 'case', 'do', 'else', 'in', 'of', 'new', 'delete', 'void', 'throw', 'yield', 'await', 'instanceof']);

// The source with comments and the contents of string, template and regular-expression literals
// replaced by spaces (newlines kept), so the rules below only see code. Expressions inside ${...}
// of a template stay code. A '/' is a regular expression when the code before it cannot end an
// operand (an operator, an opening bracket, a keyword such as return, or the start).
function stripLiterals(source: string): string {
  const out: string[] = [];
  const templateDepths: number[] = []; // brace depth at each open ${ of an enclosing template
  let depth = 0;
  let last = ''; // last code character that is not blank
  let lastWord = '';
  let i = 0;
  const blank = (from: number, to: number): void => {
    for (let k = from; k < to; k++) out.push(source[k] === '\n' ? '\n' : ' ');
  };
  // Inside a template from index `from` (just after ` or }); returns the index after the closing
  // backtick, or after ${ when an expression starts (pushing the current depth).
  const template = (from: number): number => {
    let k = from;
    while (k < source.length) {
      if (source[k] === '\\') {
        k += 2;
      } else if (source[k] === '`') {
        blank(from, k);
        out.push('`');
        return k + 1;
      } else if (source[k] === '$' && source[k + 1] === '{') {
        blank(from, k);
        out.push('${');
        templateDepths.push(depth);
        depth = 0;
        return k + 2;
      } else {
        k++;
      }
    }
    blank(from, source.length);
    return source.length;
  };
  while (i < source.length) {
    const ch = source[i];
    const next = source[i + 1];
    if (ch === '/' && next === '/') {
      const end = source.indexOf('\n', i);
      const stop = end === -1 ? source.length : end;
      blank(i, stop);
      i = stop;
    } else if (ch === '/' && next === '*') {
      const end = source.indexOf('*/', i + 2);
      const stop = end === -1 ? source.length : end + 2;
      blank(i, stop);
      i = stop;
    } else if (ch === '"' || ch === "'") {
      let k = i + 1;
      while (k < source.length && source[k] !== ch && source[k] !== '\n') k += source[k] === '\\' ? 2 : 1;
      out.push(ch);
      blank(i + 1, Math.min(k, source.length));
      if (k < source.length) out.push(source[k]);
      i = k + 1;
      last = ch;
      lastWord = '';
    } else if (ch === '`') {
      out.push('`');
      i = template(i + 1);
      last = '`';
      lastWord = '';
    } else if (ch === '/' && (last === '' || '(,=:[!&|?{};+-*%<>~^'.includes(last) || REGEX_AFTER_WORDS.has(lastWord))) {
      let k = i + 1;
      let inClass = false;
      while (k < source.length && source[k] !== '\n') {
        if (source[k] === '\\') k++;
        else if (source[k] === '[') inClass = true;
        else if (source[k] === ']') inClass = false;
        else if (source[k] === '/' && !inClass) break;
        k++;
      }
      out.push('/');
      blank(i + 1, Math.min(k, source.length));
      if (k < source.length) out.push(source[k]);
      i = k + 1;
      last = '/';
      lastWord = '';
    } else {
      if (ch === '{') depth++;
      if (ch === '}') {
        if (depth === 0 && templateDepths.length > 0) {
          depth = templateDepths.pop() as number;
          out.push('}');
          i = template(i + 1);
          last = '`';
          lastWord = '';
          continue;
        }
        depth--;
      }
      const previous = out.length > 0 ? out[out.length - 1].slice(-1) : '';
      out.push(ch);
      if (/[\w$]/.test(ch)) {
        lastWord = /[\w$]/.test(previous) ? lastWord + ch : ch;
        last = ch;
      } else if (!/\s/.test(ch)) {
        last = ch;
        lastWord = '';
      }
      i++;
    }
  }
  return out.join('');
}

// Rule breaks in code, as 'line N: what'. With processClocks the process's clocks are allowed: only
// protocol.ts reads one, for the stage times a render reports when asked (never for what it draws).
function violations(source: string, processClocks = false): string[] {
  const code = stripLiterals(source);
  const found: string[] = [];
  const line = (index: number): number => code.slice(0, index).split('\n').length;
  for (const match of code.matchAll(/(?<![\w$])Math(?![\w$])(\s*\.\s*([A-Za-z_$][\w$]*))?/g)) {
    const name = match[2];
    if (name === undefined) found.push(`line ${line(match.index)}: Math used other than as Math.<name>`);
    else if (!ALLOWED_MATH.has(name)) found.push(`line ${line(match.index)}: Math.${name}`);
  }
  for (const match of code.matchAll(/(?<![\w$])(Date|performance)(?![\w$])/g)) {
    found.push(`line ${line(match.index)}: ${match[1]}`);
  }
  for (const match of processClocks ? [] : code.matchAll(/(?<![\w$])(hrtime|uptime|cpuUsage|resourceUsage)(?![\w$])/g)) {
    found.push(`line ${line(match.index)}: process clock ${match[1]}`);
  }
  for (const match of code.matchAll(/\*\*/g)) {
    found.push(`line ${line(match.index)}: ** (exponentiation)`);
  }
  return found;
}

function names(source: string): string[] {
  return violations(source).map((entry) => entry.replace(/^line \d+: /, ''));
}

test('the scanner flags forbidden calls in code', () => {
  assert.deepEqual(names('const a = Math.sin(x);'), ['Math.sin']);
  assert.deepEqual(names('Math.random()'), ['Math.random']);
  assert.deepEqual(names('Math . cos (x)'), ['Math.cos']);
  assert.deepEqual(names('globalThis.Math.exp(1)'), ['Math.exp']);
  assert.deepEqual(names('const t = Math.PI;'), ['Math.PI']);
  assert.deepEqual(names("Math['sin'](x)"), ['Math used other than as Math.<name>']);
  assert.deepEqual(names('const M = Math; M.tan(1);'), ['Math used other than as Math.<name>']);
  assert.deepEqual(names('const now = new Date();'), ['Date']);
  assert.deepEqual(names('Date.now()'), ['Date']);
  assert.deepEqual(names('const t = performance.now();'), ['performance']);
  assert.deepEqual(names('const t = process.hrtime.bigint();'), ['process clock hrtime']);
  assert.deepEqual(names('const [s, ns] = process.hrtime(); const u = globalThis.process.uptime();'), ['process clock hrtime', 'process clock uptime']);
  assert.deepEqual(names('const { hrtime } = process; const c = process.cpuUsage(); process.resourceUsage();'),
    ['process clock hrtime', 'process clock cpuUsage', 'process clock resourceUsage']);
  assert.deepEqual(violations('const t = process.hrtime.bigint();', true), []); // protocol.ts's stage times
  assert.deepEqual(names('y = x ** 2; z **= 3;'), ['** (exponentiation)', '** (exponentiation)']);
  assert.deepEqual(names('const s = `${Math.cos(1)}`;'), ['Math.cos']);
  assert.deepEqual(names('const s = `a ${`b ${Math.log(2)}`} c`;'), ['Math.log']);
  assert.deepEqual(names('const s = `${ { a: 1 }.a } and ${Math.atan(1)}`;'), ['Math.atan']);
  assert.deepEqual(names("const re = /'/; Math.exp(1);"), ['Math.exp']);
  assert.deepEqual(names('const q = a / b / c; Math.pow(2, 3);'), ['Math.pow']);
  assert.deepEqual(names("const s = 'it\\'s'; Math.hypot(1, 2);"), ['Math.hypot']);
  assert.deepEqual(names('const n = 1;\nconst m = 2;\nMath.cbrt(8);'), ['Math.cbrt']);
  assert.equal(violations('const n = 1;\nconst m = 2;\nMath.cbrt(8);')[0], 'line 3: Math.cbrt');
});

test('the scanner ignores comments, string literals, regular expressions and look-alike names', () => {
  assert.deepEqual(names('const a = Math.sqrt(2) + Math.floor(1.5) + Math.fround(x) + Math.imul(a, b) + Math.sign(-1);'), []);
  assert.deepEqual(names('const b = Math.ceil(x) + Math.round(x) + Math.abs(x) + Math.min(1, 2) + Math.max(1, 2) + Math.trunc(x);'), []);
  assert.deepEqual(names('// Math.random() and new Date()\nconst x = 1;'), []);
  assert.deepEqual(names('/* Date performance Math.tan **\n */ const y = 2 * 3;'), []);
  assert.deepEqual(names("const s = 'Math.sin' + \"Date\" + `performance ** Math.exp`;"), []);
  assert.deepEqual(names('const re = /[/]Math.sin**/g;'), []);
  assert.deepEqual(names('const r = (x) / 2; const t = [1] / 2;'), []);
  assert.deepEqual(names('const ok = myDate + updatePerformance + MathUtil.sin + $Math + Math_;'), []);
  assert.deepEqual(names("// process.hrtime()\nconst s = 'process.uptime()'; const ok = process.stdout + hrtimes + myUptime;"), []);
});

function engineFiles(): string[] {
  return readdirSync(ENGINE, { recursive: true })
    .map((entry) => join(ENGINE, String(entry)))
    .filter((path) => statSync(path).isFile())
    .sort();
}

test('engine sources use no clocks, random sources, transcendental Math functions or **', () => {
  const files = engineFiles();
  assert.ok(files.some((path) => path.endsWith('raster.ts')), 'engine/raster.ts is scanned');
  const problems: string[] = [];
  for (const path of files) {
    const name = relative(ENGINE, path);
    for (const entry of violations(readFileSync(path, 'utf8'), name === 'protocol.ts')) problems.push(`${name} ${entry}`);
  }
  assert.deepEqual(problems, []);
  // The one clock protocol.ts reads is still found when the exception is not given.
  assert.ok(violations(readFileSync(join(ENGINE, 'protocol.ts'), 'utf8')).some((entry) => entry.endsWith('process clock hrtime')));
});
