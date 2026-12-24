/* Shared by the prototypes: helpers over ALB (data.js), tube lettering, discs, sounds. */
const TODAY=new Date('2026-12-24'),$=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fold=s=>s.normalize('NFD').replace(/[^\p{L}\p{N} ]/gu,'').toLowerCase();
const still=matchMedia('(prefers-reduced-motion:reduce)').matches;
ALB.forEach((x,i)=>{x.i=i;x.q=fold(x.a+' '+x.t+' '+x.g.join(' '));x.key=fold(x.a).replace(/^the /,'')||x.a.toLowerCase();x.c=x.c||'#8a7f8f';x.age=x.l?(TODAY-new Date(x.l))/864e5:Infinity});
const rand=n=>Math.floor(Math.random()*n),clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const pos=(s,ext,p)=>`background-image:url(${p}${s/100|0}.${ext});background-size:1000% 1000%;background-position:${s%10/9*100}% ${(s%100/10|0)/9*100}%`;
/* a sleeve: real cover if we have one, otherwise a plain sleeve with the names written on */
const sleeve=(x,cls='')=>x.s>=0?`<i class="sl ${cls}" style="${pos(x.s,'webp','c')}"></i>`:`<i class="sl none ${cls}" style="background-color:${x.c}"><b>${esc(x.a)}</b><span>${esc(x.t)}</span></i>`;
const mins=m=>!m?'':m<60?m+' min':(m/60|0)+' h '+String(m%60).padStart(2,'0');
const day=l=>l?new Date(l+'T12:00').toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric'}):'never';
const remark=x=>{
  if(!x.p&&!x.l)return x.f=='cd'?'Never played. It has started to stare.':'Never played. Not even once.';
  if(x.p>250)return'You again.';
  if(x.age<8)return'Still warm.';
  if(x.age>1460)return`Last out in ${x.l.slice(0,4)}. Blow the dust off first.`;
  if(x.age>365)return`Not been out since ${new Date(x.l+'T12:00').toLocaleDateString('en-GB',{month:'long',year:'numeric'})}.`;
  if(x.m&&x.m<25)return'Short. Good for doing the dishes.';
  if(x.m>90)return'Cancel your plans.';
  if(x.y&&x.y<1970)return'Older than most of the furniture.';
  if(x.p>100)return'A regular.';
  return'A sound choice.'};
const SORT={artist:(a,b)=>a.key.localeCompare(b.key)||a.y-b.y,year:(a,b)=>(a.y||9999)-(b.y||9999)||a.key.localeCompare(b.key),plays:(a,b)=>b.p-a.p,recent:(a,b)=>a.age-b.age||a.key.localeCompare(b.key),added:(a,b)=>b.d.localeCompare(a.d),
  colour:(a,b)=>hue(a)-hue(b)};
const hsl=h=>{const n=parseInt(h.slice(1),16),r=(n>>16)/255,g=(n>>8&255)/255,b=(n&255)/255,M=Math.max(r,g,b),d=M-Math.min(r,g,b);let H=0;if(d)H=M==r?((g-b)/d+6)%6:M==g?(b-r)/d+2:(r-g)/d+4;return[H*60,M?d/M:0,M]};
const hue=x=>{const[h,s,v]=hsl(x.c);return s<.2||v<.15?1000-v*100:Math.floor(h/24)*24+v};
const PICK={all:x=>1,vinyl:x=>x.f=='vinyl',cd:x=>x.f=='cd',never:x=>!x.p&&!x.l,dust:x=>x.l&&x.age>365,short:x=>x.m&&x.m<=40,loved:x=>x.p>=100,fresh:x=>(TODAY-new Date(x.d))/864e5<210};
/* tube lettering, as on the plugins */
const GL={A:['M0 100 30 0 60 100M13 64H47',60],D:['M0 0V100H14C72 100 72 0 14 0Z',57],E:['M48 0H0V100H48M0 50H40',48],F:['M48 0H0V100M0 48H38',46],G:['M58 20C46-8 0-6 0 50 0 106 60 108 60 56H36',60],I:['M0 0V100',0],L:['M0 0V100H44',44],M:['M0 100V0L34 60 68 0V100',68],N:['M0 100V0L54 100V0',54],P:['M0 100V0H24C62 0 62 54 24 54H0',52],S:['M50 14C36-8 0-4 2 24 4 52 52 44 52 74 52 106 10 108 0 84',52]};
const tube=(word,ink,col,hi)=>{let x=20,p='';[...word].forEach((c,i)=>{if(c==' '){x+=36;return}const g=GL[c],r=[-2,1.5,-1,2,-1.5][i%5];p+=`<path d="${g[0]}" transform="translate(${x} ${20+(i%2)*4}) rotate(${r} ${g[1]/2} 50)"/>`;x+=g[1]+34});
  return`<svg viewBox="0 0 ${x-14} 146" role="img" aria-label="${word}" fill="none" stroke-linecap="round" stroke-linejoin="round"><g stroke="${ink}" stroke-width="29">${p}</g><g stroke="${col}" stroke-width="19">${p}</g><g stroke="${hi}" stroke-width="4">${p}</g></svg>`};
/* a record, or a CD */
const disc=(x,ink)=>x.f=='cd'?`<circle r="100" fill="#dfe4ea" stroke="${ink}" stroke-width="5"/><path d="M0 0-34-91A97 97 0 0 1 4-97Z" fill="#f4a9b5"/><path d="M0 0 4-97A97 97 0 0 1 40-88Z" fill="#f7dc8b"/><path d="M0 0 34 91A97 97 0 0 1-4 97Z" fill="#a4dccb"/><path d="M0 0-4 97A97 97 0 0 1-40 88Z" fill="#a9c4ef"/><circle r="38" fill="${x.c}" stroke="${ink}" stroke-width="4"/><circle r="13" fill="#fdf6e6" stroke="${ink}" stroke-width="4"/>`
 :`<circle r="100" fill="#26222f" stroke="${ink}" stroke-width="5"/><g fill="none" stroke="#443d52" stroke-width="2.5"><circle r="86"/><circle r="74"/><circle r="62"/><circle r="50"/></g><path d="M0 0-52-78A94 94 0 0 1-22-91Z" fill="#6b627c"/><path d="M0 0 52 78A94 94 0 0 1 22 91Z" fill="#6b627c"/><circle r="36" fill="${x.c}" stroke="${ink}" stroke-width="4"/><path d="M-24 12H24M-17 21H17" stroke="${ink}" stroke-width="3" opacity=".55"/><circle r="5" fill="#fdf6e6" stroke="${ink}" stroke-width="3"/>`;
/* small noises, off until asked for */
let AC,loud=false;
const noise=(type,v=.2)=>{if(!loud)return;AC=AC||new AudioContext();const t=AC.currentTime,g=AC.createGain();g.connect(AC.destination);
  if(type=='flip'||type=='needle'){const n=type=='flip'?.06:.5,b=AC.createBuffer(1,AC.sampleRate*n,AC.sampleRate),d=b.getChannelData(0);for(let i=0;i<d.length;i++)d[i]=type=='flip'?(Math.random()*2-1)*(1-i/d.length):(Math.random()<.004?Math.random()*2-1:(Math.random()-.5)*.05);const s=AC.createBufferSource(),f=AC.createBiquadFilter();s.buffer=b;f.type='bandpass';f.frequency.value=type=='flip'?1500+Math.random()*900:2600;g.gain.value=type=='flip'?v*1.6:v*2;s.connect(f).connect(g);s.start()}
  else{const o=AC.createOscillator();o.type=type=='beep'?'square':'triangle';o.frequency.setValueAtTime(type=='beep'?880:190,t);if(type!='beep')o.frequency.exponentialRampToValueAtTime(60,t+.12);g.gain.setValueAtTime(type=='beep'?v*.25:v*2,t);g.gain.exponentialRampToValueAtTime(.001,t+.14);o.connect(g);o.start();o.stop(t+.15)}};
const soundBtn=b=>{const f=()=>{b.textContent='Sound: '+(loud?'on':'off');b.setAttribute('aria-pressed',loud)};b.onclick=()=>{loud=!loud;f();noise('thud')};f()};
