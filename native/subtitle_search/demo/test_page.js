// node demo/test_page.js [folder for pictures]     The page in a real browser: every example, an edit behind the index's back, a replacement.
const { chromium } = require('playwright');
const assert = require('assert');
const path = require('path');
const shots = process.argv[2];

(async () => {
  const browser = await chromium.launch();
  const errors = [];
  const open = async (width, height, colorScheme) => {
    const page = await browser.newPage({ viewport: { width, height }, colorScheme });
    page.on('pageerror', e => errors.push(e.message));
    await page.route(/^https?:/, r => r.abort());
    await page.goto('file://' + path.join(__dirname, 'subtitle-search.html'));
    await page.waitForSelector('html[data-ready]');
    return page;
  };
  const page = await open(1280, 900, 'light');
  const keys = () => page.$$eval('#found [data-key]', l => l.map(e => e.dataset.key));
  const state = () => page.textContent('#state');
  const ask = async (q, how) => { await page.selectOption('#how', how); await page.fill('#q', q); await page.press('#q', 'Enter'); return keys(); };
  if (shots) await page.screenshot({ path: `${shots}/wide.png` });

  for (const [q, how, some] of [['dimo', 'smart', 'dimo1'], ['終末地', 'smart', 'zhongmo'], ['15000', 'smart', 'money'], ['火焰冲锋', 'smart', 'split1'], ['实力', 'smart', 'homo'], ['刚刚那个技能', 'ask', 'skill_err'],
    ['迪莫第一次介绍', 'ask', 'dimo1'], ['兔白说完之后小鹿笑了', 'ask', 'joke'], ['迪莫和抓挠相距十秒以内', 'ask', 'scratch'], ['找出相同句子重复出现的位置', 'ask', 'kaidan1'], ['boss二阶段', 'smart', 'boss2'], ['哈{4,}|笑死', 'regex', 'laugh1']]) {
    assert((await ask(q, how)).includes(some), `${q}: ${await keys()} — ${await state()}`);
  }
  assert.deepEqual(await ask('（', 'regex'), []);
  await ask('(', 'regex');
  assert(await page.$('#stop .stop'), 'a broken expression is explained');

  // The playback position decides what 刚刚 means.
  await page.evaluate(() => { document.getElementById('head').value = 36500; });
  assert.equal((await ask('刚刚那个技能', 'ask'))[0], 'scratch');

  // An edit the index was not told of: no old results, then a way on.
  await ask('迪莫', 'exact');
  await page.uncheck('#auto');
  await page.evaluate(() => { const e = document.querySelector('[data-key=dimo1]'); e.textContent = '这位是别人'; e.dispatchEvent(new FocusEvent('focusout', { bubbles: true })); });
  assert.deepEqual(await keys(), []);
  if (shots) await page.screenshot({ path: `${shots}/stale.png` });
  await page.click('#catch');
  assert(!(await keys()).includes('dimo1') && (await keys()).includes('dimo2'));
  await page.check('#auto');

  // Replacing: only the very words are ticked, protected captions stay, and it can be taken back.
  await ask('迪莫', 'smart');
  await page.click('#plan');
  assert.deepEqual(await page.$$eval('#surfaces input', l => l.map(e => e.checked)), [true, false]);
  assert.match(await page.textContent('#skips'), /已鎖定 1 處.*軌道已鎖定 1 處.*人工確認過 1 處.*人工改過 1 處/);
  if (shots) await page.screenshot({ path: `${shots}/replace.png`, fullPage: true });
  await page.click('#apply');
  assert.match(await page.textContent('#told'), /^改了 3 條裡的 3 處/);
  assert((await ask('迪摩', 'exact')).includes('dimo2'));
  assert((await ask('迪莫', 'exact')).includes('locked'));
  await page.click('#undo');
  assert.deepEqual(await ask('迪摩', 'exact'), []);

  await page.click('#sizes [data-n="100000"]');
  await page.waitForFunction(() => /100,000/.test(document.getElementById('numbers').textContent), null, { timeout: 60000 });
  const big = await ask('迪莫', 'smart');
  assert.equal(big.length, 50);
  console.log('100,000 captions in the page:', (await page.textContent('#numbers')).trim(), '|', (await state()).trim());
  if (shots) await page.screenshot({ path: `${shots}/large.png` });

  for (const [w, h, scheme, file] of [[400, 860, 'light', 'phone'], [720, 900, 'dark', 'dark']]) {
    const small = await open(w, h, scheme);
    assert.equal(await small.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `${w}px scrolls sideways`);
    if (shots) await small.screenshot({ path: `${shots}/${file}.png`, fullPage: true });
  }
  assert.deepEqual(errors, []);
  console.log('page: all checks passed');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
