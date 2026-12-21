'use strict';
/* The ready-made cards. ``CARD`` is one checked card (app/bunny_draw_data.py); words go in as text, never as HTML. */
(()=>{
const D=tubai.data,C=CARD;
const h=(name,given={},...inside)=>{const [tag,...cls]=name.split('.');const e=document.createElement(tag||'div');if(cls.length)e.className=cls.join(' ');
  for(const [k,v] of Object.entries(given)){if(k==='style')e.style.cssText=v;else if(k.startsWith('on'))e.addEventListener(k.slice(2),v);else if(v!==false&&v!=null)e.setAttribute(k,v===true?'':v)}
  for(const one of inside.flat(9))if(one!=null&&one!==false)e.append(one);return e};
const clock=s=>{s=Math.max(0,Math.floor(s));const p=n=>String(n).padStart(2,'0'),r=`${p(Math.floor(s/60)%60)}:${p(s%60)}`;return s<3600?r:`${Math.floor(s/3600)}:${r}`};
const length=s=>{s=Math.round(s);return s<60?`${s} 秒`:s<3600?(s%60?`${Math.floor(s/60)} 分 ${String(s%60).padStart(2,'0')} 秒`:`${s/60} 分钟`):(Math.floor(s/60)%60?`${Math.floor(s/3600)} 小时 ${Math.floor(s/60)%60} 分`:`${Math.floor(s/3600)} 小时`)};
const title=(t,small)=>t||small?h('div.ct',{},t||'',small?h('small',{},small):null):null;
const marked=t=>String(t).split(/(\*\*[^*]+\*\*)/).map(p=>p.startsWith('**')?h('b',{},p.slice(2,-2)):p);
const show=(...e)=>{document.body.replaceChildren(...e.flat(9).filter(Boolean))};
const put=t=>()=>tubai.ask(t);

const draw={
 map(){const n=C.parts,most=Math.max(1,...n.map(p=>p.length));let at=C.at,all=false;
  const span=i=>`${clock(i*C.step)}–${clock(Math.min(D.seconds,(i+1)*C.step))}`;
  const go=()=>{const list=n[at]||[],few=all?list:list.slice(0,4);
   show(title(C.title||'哪里要看',`共 ${D.issues.length} 处，每根是 ${length(C.step)}`),
    h('div.bars',{},n.map((p,i)=>h('button'+(i===at?'.on':''),{'aria-label':`${span(i)}，${p.length} 处`,onclick(){at=i;all=false;go()}},
      h('span.tip',{},`${span(i)} · ${p.length} 处`),i===at&&p.length?h('b',{style:`bottom:calc(${p.length/most*100}% + 3px)`},String(p.length)):null,h('u',{style:`height:${p.length?p.length/most*100:1.2}%`})))),
    h('div.ax',{},[0,.25,.5,.75,1].map(k=>h('span',{},k?clock(D.seconds*k):'开头'))),
    h('div',{style:'margin-top:16px'},title(span(at),`${list.length} 处`)),
    h('div.cues',{},few.length?few.map(c=>h('div.cue',{},h('time',{},clock(c.at)),h('div',{},c.text||'（这一段没有字）',h('small',{},c.kind)),h('button.go',{onclick:()=>tubai.jump(c.at)},'跳过去'))):h('div.cue',{},h('div',{},'这一段没有要看的。'))),
    list.length>few.length?h('button.go',{onclick(){all=true;go()}},`再看 ${list.length-few.length} 处`):null)};go()},
 lanes(){const w=Math.max(.5,C.to-C.from),x=s=>(s-C.from)/w*100;
  show(title(C.title||`${clock(C.from)} 到 ${clock(C.to)}`,C.small),h('div',{style:'margin-top:12px'},C.lanes.map(l=>h('div.lane',{},h('span',{title:l.name},l.name),h('div.tr',{},l.cues.map(c=>{
   const a=Math.max(0,x(c.start)),b=Math.min(100,x(c.end));return h('button'+(c.hot?'.hot':''),{style:`left:${a}%;width:${Math.max(1.5,b-a)}%`,title:c.text,onclick:()=>tubai.jump(c.start)},c.text)}))))),
   C.note?h('p.note',{},marked(C.note)):null)},
 numbers(){show(title(C.title),h('div.nums',C.title?{}:{style:'margin-top:0'},C.items.map(i=>h('div',{},h('b.big',{},String(i.value)),h('span',{},i.label)))));
  const fit=()=>{for(const b of document.querySelectorAll('.nums .big')){let s=40;b.style.fontSize=s+'px';while(b.scrollWidth>b.clientWidth&&s>18)b.style.fontSize=--s+'px'}};fit();document.fonts.ready.then(fit)},
 steps(){show(title(C.title),h('div.steps',C.title?{style:'margin-top:8px'}:{},C.items.map((s,i)=>{const done=i+1<C.now,now=i+1===C.now;
   return h('div.st'+(done?'.ok':now?'.now':''),{},h('span.n',{},done?'':String(i+1)),h('div',{},marked(s.text),s.note?h('small',{},s.note):null))})))},
 compare(){show(h('div.pairs',{},C.items.map(p=>h('div.pair'+(p.best?'.best':''),{},h('h4',{},p.title,p.badge?h('span',{},p.badge):null),
   p.rows.map(r=>h('div.md',{},r.logo?h('img',{src:r.logo,alt:''}):h('i'),h('div',{},r.name,r.note?h('small',{},r.note):null))),p.ask?[h('div.sp'),h('button.p'+(p.best?'.a':''),{onclick:put(p.ask)},p.button||'就选这个')]:null))))},
 chart(){const most=Math.max(1e-9,...C.items.map(i=>Math.abs(i.value))),word=v=>`${Math.round(v*100)/100}${C.unit||''}`,flat=C.items.length<=8||C.items.some(i=>i.label.length>5);
  show(title(C.title,C.small),flat?h('div.hb',{},C.items.map((i,k)=>[h('span',{},i.label),h('div'+(k===C.hot?'.on':''),{},h('u',{style:`width:${Math.abs(i.value)/most*78}%`}),h('b',{},word(i.value)))]))
   :[h('div.bars',{},C.items.map((i,k)=>h('button'+(k===C.hot?'.on':''),{'aria-label':`${i.label} ${word(i.value)}`},h('span.tip',{},`${i.label} · ${word(i.value)}`),k===C.hot?h('b',{style:`bottom:calc(${Math.abs(i.value)/most*100}% + 3px)`},word(i.value)):null,h('u',{style:`height:${Math.max(1.2,Math.abs(i.value)/most*100)}%`})))),
     h('div.ax',{},[C.items[0],C.items[Math.floor(C.items.length/2)],C.items[C.items.length-1]].map(i=>h('span',{},i.label)))],C.note?h('p.note',{},marked(C.note)):null)},
 diff(){show(title(C.title,C.small),h('div.diff',{},h('p',{},h('span',{},'原来'),h('span',{},cut(C.before,C.after,'del'))),h('p',{},h('span',{},'现在'),h('span',{},cut(C.after,C.before,'ins')))),
   C.ask?h('div.row',{},h('button.p.a',{onclick:put(C.ask)},'就用这个')):null)},
 check(){show(title(C.title),h('div.chk',{},C.items.map(t=>h('label',{},h('input',{type:'checkbox',checked:t.done}),t.text))))},
 size(){let m=C.mbps,s=D.seconds;const gb=h('div.big',{style:'margin-top:14px'}),mb=h('b'),len=h('b');
  const paint=()=>{const v=(m+C.audio)*s*125000;gb.replaceChildren(v>=1e9?(v/1e9).toFixed(1):String(Math.max(1,Math.round(v/1e6))),h('small',{},v>=1e9?'GB':'MB'));mb.textContent=`${m} Mbps`;len.textContent=length(s)};
  const bar=(name,min,max,step,value,set,out)=>{const r=h('input',{type:'range',min,max,step,value,'aria-label':name});const f=()=>r.style.setProperty('--v',(r.value-min)/(max-min)*100+'%');
   r.addEventListener('input',()=>{set(+r.value);f();paint()});f();return h('div.sl',{},h('span',{},name),r,out)};
  show(title('导出来大概多大',length(D.seconds)),gb,bar('画面码率',2,60,1,m,v=>m=v,mb),bar('导出长度',1,Math.max(2,Math.ceil(D.seconds)),1,Math.ceil(D.seconds),v=>s=Math.min(v,D.seconds),len),
   h('div.row',{},h('button.p.a',{onclick:()=>tubai.ask(`导出时画面码率用 ${m} Mbps`)},'照这样导出')));paint()},
 style(){let on=C.now;const go=()=>show(h('div.sty',{},C.items.map((s,i)=>h('button'+(i===on?'.on':''),{onclick(){on=i;go();tubai.ask(`把字幕换成「${s.name}」`)}},h('div.v',{},h('span',{style:`color:${s.color};${s.stroke?`-webkit-text-stroke:5px ${s.stroke};`:''}${s.ground?`background:${s.ground};padding:4px 10px;`:''}`},C.sample)),s.name))));go()}};
const cut=(a,b,tag)=>{let i=0,j=0;while(i<a.length&&a[i]===b[i])i++;while(j<a.length-i&&j<b.length-i&&a[a.length-1-j]===b[b.length-1-j])j++;
 const mid=a.slice(i,a.length-j);return [a.slice(0,i),mid?h(tag,{},mid):null,a.slice(a.length-j)].filter(Boolean)};
draw[C.kind]();
})();
