/* Shared by the prototypes: album helpers, filter controls, and the opened record. */
const TODAY=new Date('2026-12-24'),$=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fold=s=>s.normalize('NFD').replace(/[^\p{L}\p{N} ]/gu,'').toLowerCase();
const still=matchMedia('(prefers-reduced-motion:reduce)').matches,rand=n=>Math.floor(Math.random()*n),clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const rgb=h=>{const n=parseInt(h.slice(1),16);return[n>>16,n>>8&255,n&255]};
const lum=h=>{const[r,g,b]=rgb(h).map(v=>(v/=255)<=.04045?v/12.92:((v+.055)/1.055)**2.4);return .2126*r+.7152*g+.0722*b};
const inkOn=h=>lum(h)>.19?'#0b0b0b':'#ffffff';
const hsv=h=>{const[r,g,b]=rgb(h).map(v=>v/255),M=Math.max(r,g,b),d=M-Math.min(r,g,b);let H=0;if(d)H=M==r?((g-b)/d+6)%6:M==g?(b-r)/d+2:(r-g)/d+4;return[H*60,M?d/M:0,M]};
const SPARE=['#e8452c','#f4b400','#1f7a4d','#2457d6','#e86aa6','#6b35c9','#0f9fb0','#f07f1a'];
ALB.forEach((x,i)=>{x.i=i;if(x.s<0)x.c=SPARE[[...x.a].reduce((s,c)=>s+c.charCodeAt(0),0)%8];x.q=fold(x.a+' '+x.t+' '+x.g.join(' ')+' '+x.y);x.key=fold(x.a).replace(/^the /,'')||x.a;x.age=x.l?(TODAY-new Date(x.l))/864e5:Infinity;const[h,s,v]=hsv(x.c);x.h=s<.22||v<.16?1e3-v*100:Math.floor(((h+12)%360)/20)*20+(1-v)*19;x.ink=inkOn(x.c)});
const pos=(s,per,p)=>{const n=per*per,k=s%n;return`background-image:url(${p}${s/n|0}.webp);background-size:${per*100}% ${per*100}%;background-position:${k%per/(per-1)*100}% ${(k/per|0)/(per-1)*100}%`};
/* small art, or small art with the sharp version laid over it when it arrives */
const art=(x,big)=>x.s<0?`<i class="art no" style="background:${x.c};color:${x.ink}"><b>${esc(x.a)}</b>${esc(x.t)}</i>`:`<i class="art" style="${pos(x.s,10,'c')}">${big?`<i class="art" style="${pos(x.s,4,'h')}"></i>`:''}</i>`;
const mins=m=>m<60?m+' min':(m/60|0)+' h '+String(m%60).padStart(2,'0');
const day=l=>l?new Date(l+'T12:00').toLocaleDateString('en-GB',{day:'numeric',month:'long',year:'numeric'}):'Never';
const byArtist=(a,b)=>a.key.localeCompare(b.key)||a.y-b.y;
const SORT={artist:['Artist',byArtist],colour:['Colour',(a,b)=>a.h-b.h],year:['Year',(a,b)=>(a.y||9999)-(b.y||9999)||byArtist(a,b)],plays:['Most played',(a,b)=>b.p-a.p||byArtist(a,b)],recent:['Last played',(a,b)=>a.age-b.age||byArtist(a,b)],added:['Newest here',(a,b)=>b.d.localeCompare(a.d)||byArtist(a,b)]};
const SHOW={all:['Everything',()=>1],vinyl:['Vinyl',x=>x.f=='vinyl'],cd:['CDs',x=>x.f=='cd'],never:['Never played',x=>!x.p&&!x.l],dust:['Not played in a year',x=>x.l&&x.age>365],short:['45 minutes or less',x=>x.m&&x.m<=45],loved:['100 plays or more',x=>x.p>=100]};
const F={show:'all',sort:'artist',q:''};
const pickList=()=>{const w=fold(F.q).split(' ').filter(Boolean);return ALB.filter(x=>SHOW[F.show][1](x)&&w.every(k=>x.q.includes(k))).sort(SORT[F.sort][1])};
const controls=(el,sort,change)=>{F.sort=sort;const o=(m,v)=>Object.entries(m).map(([k,[n]])=>`<option value="${k}"${k==v?' selected':''}>${n}</option>`).join('');
  el.innerHTML=`<input id="q" type="search" placeholder="Search" aria-label="Search artists, titles, genres"><label>Show<select id="show">${o(SHOW,F.show)}</select></label><label>Sort<select id="sort">${o(SORT,F.sort)}</select></label><button id="any">Surprise me</button>`;
  $('#q').oninput=e=>{F.q=e.target.value;change('q')};for(const k of['show','sort'])$('#'+k).onchange=e=>{F[k]=e.target.value;change(k)}};
const facts=x=>[[x.y||null,x.f=='cd'?'CD':'Vinyl'],[x.p?x.p.toLocaleString('en-GB'):'0',x.p==1?'play':'plays'],[x.m?mins(x.m):null,'long']].filter(f=>f[0]!=null).map(([a,b])=>`<div><b>${a}</b>${b}</div>`).join('');
/* the opened record: the sleeve grows out of wherever it was, its colour takes the page */
const Open={x:null,list:[],from:null,onclose:null,
 el(){let d=$('#open');if(!d){d=document.createElement('div');d.id='open';d.setAttribute('role','dialog');d.setAttribute('aria-modal','true');d.hidden=true;document.body.append(d);d.onclick=e=>{const b=e.target.closest('[data-go]');if(b)return this.go(b.dataset.go);const m=e.target.closest('[data-i]');if(m)return this.fill(ALB[m.dataset.i]);if(e.target.closest('.shut')||e.target==d)this.close()}}return d},
 show(x,rect,list,onclose){this.list=list;this.onclose=onclose;this.last=document.activeElement;const d=this.el();d.hidden=false;this.fill(x);document.documentElement.classList.add('opened');const c=$('.cover',d),r=c.getBoundingClientRect();
  if(rect&&!still){c.animate([{transform:`translate(${rect.x-r.x}px,${rect.y-r.y}px) scale(${rect.width/r.width})`},{transform:'none'}],{duration:520,easing:'cubic-bezier(.2,.9,.25,1)'});d.animate([{backgroundColor:x.c+'00'},{backgroundColor:x.c}],{duration:380});$('.words',d).animate([{opacity:0,transform:'translateY(40px)'},{opacity:1,transform:'none'}],{duration:480,delay:120,fill:'backwards',easing:'cubic-bezier(.2,.9,.25,1)'})}$('.shut',d).focus({preventScroll:true})},
 fill(x){this.x=x;const d=this.el(),more=ALB.filter(y=>y.key==x.key&&y!=x).sort((a,b)=>a.y-b.y);d.setAttribute('aria-label',x.a+', '+x.t);d.style.cssText=`background:${x.c};color:${x.ink}`;
  d.innerHTML=`<div class="cover">${art(x,1)}</div><div class="words"><h2>${esc(x.a)}</h2><h3>${esc(x.t)}</h3><div class="facts">${facts(x)}</div><p>${x.l?'Last played '+day(x.l):'Never played'}${x.g.length?'<br>'+esc(x.g.join(', ')):''}</p>${more.length?`<div class="more">${more.map(y=>`<button data-i="${y.i}" aria-label="${esc(y.t)}" title="${esc(y.t)}">${art(y)}</button>`).join('')}</div>`:''}</div><div class="nav"><button data-go="-1">Previous</button><button data-go="1">Next</button><button class="shut">Close</button></div>`;d.scrollTop=0},
 go(n){const i=this.list.indexOf(this.x),y=this.list[(Math.max(i,0)+ +n+this.list.length)%this.list.length];if(!y)return;this.fill(y);if(!still)$('.cover',this.el()).animate([{transform:`translateX(${n*90}px) rotate(${n*3}deg)`,opacity:.2},{transform:'none',opacity:1}],{duration:340,easing:'cubic-bezier(.2,.9,.25,1)'})},
 close(){const d=this.el();if(d.hidden)return;d.hidden=true;document.documentElement.classList.remove('opened');this.onclose?.(this.x);this.last?.focus?.({preventScroll:true})}};
addEventListener('keydown',e=>{const d=$('#open');if(!d||d.hidden)return;if(e.key=='Escape')Open.close();if(e.key=='ArrowRight')Open.go(1);if(e.key=='ArrowLeft')Open.go(-1);if(e.key=='Tab'){const f=$$('button',d),a=document.activeElement;if(e.shiftKey&&a==f[0]){e.preventDefault();f.at(-1).focus()}else if(!e.shiftKey&&a==f.at(-1)){e.preventDefault();f[0].focus()}}});
