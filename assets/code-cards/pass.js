// 时钟：软件每画一张叫一次 frame(秒数)。画面用「短边 1080」的尺子量，横的竖的都不会出界。
const P=JSON.parse(document.getElementById('params').textContent),END=P.seconds,K=Math.min(innerWidth,innerHeight)/1080,W=innerWidth/K,H=innerHeight/K;
const S=document.getElementById('stage'),$=q=>S.querySelector(q),$$=q=>[...S.querySelectorAll(q)];
S.style.width=W+'px';S.style.height=H+'px';S.style.transform=`scale(${K})`;document.body.style.setProperty('--gold',P.ink);
const clamp=(x,a=0,b=1)=>Math.max(a,Math.min(b,x)),at=(t,a,b)=>clamp((t-a)/(b-a)),mix=(a,b,p)=>a+(b-a)*p;
const out3=p=>1-(1-p)**3,out5=p=>1-(1-p)**5,inout=p=>p<.5?4*p**3:1-(-2*p+2)**3/2;
const swing=(t,a,f=7,d=3.2)=>t<=0?a:a*Math.exp(-d*t)*Math.cos(f*t);
const gone=(t,s=.3)=>inout(at(t,END-s-.05,END-.05)),safe=x=>String(x??'').replace(/[&<>"]/g,c=>`&#${c.charCodeAt(0)};`);
// 太长的字缩小到放得下，字体载入以后量一次。
const fit=(e,wide)=>{const has=e.scrollWidth;if(has>wide)e.style.fontSize=parseFloat(getComputedStyle(e).fontSize)*wide/has+'px'};
// 一块从上面吊下来的牌子：先写好里面的东西，再叫 hang(t) 让它进场和退场。
const board=inside=>{S.innerHTML=`<div class="board"><div class="strap" style="left:32%;height:424px"></div><div class="strap" style="left:68%;height:424px"></div><div class="plate"><div class="edge"></div>${P.title?`<div class="head"><i></i>${safe(P.title)}${P.title_small?`<em>${safe(P.title_small)}</em>`:''}</div>`:''}${inside}</div><div class="clasp" style="left:32%;top:108px;width:44px;height:20px;margin-left:-22px"></div><div class="clasp" style="left:68%;top:108px;width:44px;height:20px;margin-left:-22px"></div></div>`};
const hang=t=>{const b=$('.board'),k=Math.min(1,(W-60)/964,(H-40)/b.offsetHeight),wide=964*k;
  b.style.left=clamp(W*P.x/100-wide/2,30,Math.max(30,W-wide-30))-(964-wide)/2+'px';
  b.style.transform=`translateY(${mix(-1,0,out5(at(t,0,.42)))*(b.offsetHeight*k+60)-gone(t)*(b.offsetHeight*k+60)}px) rotate(${swing(t-.2,-3.2,6,2.6)}deg) scale(${k})`};
