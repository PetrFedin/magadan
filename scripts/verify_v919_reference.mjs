// Independent archive-only reference calculation; no operational outputs.
import fs from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const raw=fs.readFileSync('data/r-arcticnet/kolyma_ust_srednekan_5858_monthly_m3s.tsv');
assert.equal(createHash('sha256').update(raw).digest('hex'),'d514cf2eec647db759fd55f256ce004ef5a965204f222272d2cacfaccd64194c');
const report=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const q=[];
for(const line of raw.toString('utf8').split(/\r?\n/).slice(1).filter(Boolean)){
  const fields=line.split('\t');assert.equal(fields[0],'5858');
  for(const v of fields.slice(3,15))q.push(v.trim()===''?null:Number(v));
}
assert.equal(q.length,816);
const mean=a=>a.reduce((s,x)=>s+x,0)/a.length;
const quant=(e,p)=>{const a=e.slice().sort((x,y)=>x-y),r=p*(a.length-1),k=Math.floor(r);return a[k]+(a[Math.min(k+1,a.length-1)]-a[k])*(r-k);};
const ar=(h,d)=>{assert.equal(h.length,240);assert(h.every(v=>Number.isFinite(v)&&v>=0));const z=h.map(Math.log1p),v=z.slice(d).map((x,i)=>x-z[i]),x=v.slice(0,-1),y=v.slice(1),mx=mean(x),my=mean(y),b=x.reduce((s,a,i)=>s+(a-mx)*(y[i]-my),0)/x.reduce((s,a)=>s+(a-mx)**2,0);return z[z.length-d]+my+b*(v.at(-1)-mx);};
const cache=new Map(),rows=[];
for(let t=240;t<804;t++){
  const p=[ar(q.slice(t-240,t),1),ar(q.slice(t-240,t),12)];cache.set(t,p);if(t<480)continue;
  const c=Array.from({length:20},(_,i)=>q[t-12*(i+1)]);
  const e=[0,1].map(j=>Array.from({length:20},(_,i)=>{const k=t-12*(i+1);return Math.max(0,Math.expm1(p[j]+Math.log1p(q[k])-cache.get(k)[j]));}));
  const ensembles=[c,e[0],e[1],[...c,...e[0],...e[1]]];
  rows.push({year:1933+Math.floor(t/12),month:t%12+1,y:q[t],bounds:ensembles.map(a=>({median:quant(a,.5),80:[quant(a,.1),quant(a,.9)],95:[quant(a,.025),quant(a,.975)]}))});
}
assert.equal(rows.length,324);
const models=['climatology','arima_110','sarima_100_010_12','equal_weight_mixture'];
const methods=['raw','pooled_log_expansion','seasonal_log_expansion'];
const configs=models.flatMap((m,j)=>methods.map(method=>({id:m+':'+method,j,method})));
const levels=[80,95],quarter=m=>Math.floor((m-1)/3);
const keys=['coverage80','coverage95','width80','width95','interval_score80','interval_score95','mae','wis','nesting_repair_rate'];
const nc=(b,y)=>Math.max(0,Math.log1p(b[0])-Math.log1p(y),Math.log1p(y)-Math.log1p(b[1]));
function order(a,l){const v=a.slice().sort((a,b)=>a-b),k=Math.ceil((a.length+1)*l/100);assert(k<=a.length);return v[k-1];}
function score(p,y,repaired){
  const out={};
  for(const l of levels){
    const [lo,hi]=p[l],alpha=(100-l)/100;
    out['coverage'+l]=Number(lo<=y&&y<=hi);out['width'+l]=hi-lo;
    out['interval_score'+l]=hi-lo+2/alpha*(Math.max(0,lo-y)+Math.max(0,y-hi));
  }
  out.mae=Math.abs(p.median-y);out.wis=(.5*out.mae+.1*out.interval_score80+.025*out.interval_score95)/2.5;
  out.nesting_repair_rate=Number(repaired);return out;
}
const byYear={},selections={},annual={};
const years=Array.from({length:17},(_,i)=>1983+i);
const summarize=rs=>({n:rs.length,...Object.fromEntries(keys.map(k=>[k,mean(rs.map(r=>r[k]))]))});
const near=(a,b)=>assert(Math.abs(a-b)<0.00004,`oracle mismatch: ${a} vs ${b}`);
for(const year of years){
  if(year>=1988){
    const past=Array.from({length:5},(_,i)=>year-5+i);
    const values=configs.map(c=>mean(past.map(y=>annual[y][c.id].wis)));
    selections[year]=configs[values.indexOf(Math.min(...values))].id;
  }
  const past=rows.filter(r=>r.year>=year-10&&r.year<year),target=rows.filter(r=>r.year===year);
  assert.equal(past.length,120);assert.equal(target.length,12);
  byYear[year]={};annual[year]={};
  for(const c of configs){
    byYear[year][c.id]=target.map(r=>{
      const b=r.bounds[c.j],p={median:b.median,80:b[80].slice(),95:b[95].slice()};
      let repaired=false;
      if(c.method!=='raw'){
        const cal=c.method==='seasonal_log_expansion'?past.filter(x=>quarter(x.month)===quarter(r.month)):past;
        for(const l of levels){const delta=order(cal.map(x=>nc(x.bounds[c.j][l],x.y)),l);if(delta>0)p[l]=[Math.max(0,Math.expm1(Math.log1p(b[l][0])-delta)),Math.expm1(Math.log1p(b[l][1])+delta)];}
        repaired=p[95][0]>p[80][0]||p[95][1]<p[80][1];
        p[95]=[Math.min(p[80][0],p[95][0]),Math.max(p[80][1],p[95][1])];
      }
      return score(p,r.y,repaired);
    });
    annual[year][c.id]=summarize(byYear[year][c.id]);
  }
}
const outer=years.slice(5);
function compare(a,b){assert.equal(a.n,b.n);for(const k of keys)near(a[k],b[k]);}
for(const c of configs){
  compare(summarize(years.flatMap(y=>byYear[y][c.id])),report.calibrated_period_scores[c.id]);
  compare(summarize(outer.flatMap(y=>byYear[y][c.id])),report.outer_scores[c.id]);
}
assert.deepEqual(selections,report.adaptive_selection.selections_by_year);
compare(summarize(outer.flatMap(y=>byYear[y][selections[y]])),report.adaptive_selection.scores);
const base='climatology:raw';
const ids={pooled:'climatology:pooled_log_expansion',seasonal:'climatology:seasonal_log_expansion'};
for(const id of [base,...Object.values(ids)])for(let k=0;k<4;k++){
  compare(summarize(outer.flatMap(y=>byYear[y][id].slice(k*3,k*3+3))),report.quarter_diagnostics.scores[id][String(k+1)]);
}
const differences=Object.fromEntries(Object.entries(ids).map(([k,id])=>[k,outer.map(y=>annual[y][id].wis-annual[y][base].wis)]));
differences.selected=outer.map(y=>annual[y][selections[y]].wis-annual[y][base].wis);
for(const L of [1,3,5]){
  let state=91718+L;const out=Object.fromEntries(Object.keys(differences).map(k=>[k,[]]));
  for(let b=0;b<4000;b++){let idx=[];while(idx.length<12){state=(state*48271)%2147483647;const s=Math.floor(state*(12-L+1)/2147483647);for(let i=0;i<L&&idx.length<12;i++)idx.push(s+i);}for(const k in differences)out[k].push(mean(idx.map(i=>differences[k][i])));}
  for(const k in differences){const a=report.paired_bootstrap.results[String(L)][k];near(mean(differences[k]),a.mean_wis_difference);near(quant(out[k],.025),a.percentile_95[0]);near(quant(out[k],.975),a.percentile_95[1]);}
}
assert.equal(report.conformal_coverage_guaranteed,false);
assert.equal(report.production_ready,false);
console.log('V919_INDEPENDENT_JS_ORACLE_PASS: 12 configurations, quarters, selection and paired intervals');
