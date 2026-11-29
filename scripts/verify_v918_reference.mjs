// Independent JS oracle: rebuild forecasts and paired resampling from frozen TSV.
import fs from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const raw=fs.readFileSync('data/r-arcticnet/kolyma_ust_srednekan_5858_monthly_m3s.tsv');
assert.equal(createHash('sha256').update(raw).digest('hex'),
'd514cf2eec647db759fd55f256ce004ef5a965204f222272d2cacfaccd64194c');
const report=JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const q=[];
for(const line of raw.toString('utf8').split(/\r?\n/).slice(1).filter(Boolean)){
  const fields=line.split('\t'); assert.equal(fields[0],'5858');
  for(const v of fields.slice(3,15))q.push(v.trim()===''?null:Number(v));
}
assert.equal(q.length,816);
const sum=a=>a.reduce((s,x)=>s+x,0),mean=a=>sum(a)/a.length;
const quant=(e,p)=>{const a=e.slice().sort((x,y)=>x-y),r=p*(a.length-1),k=Math.floor(r);return a[k]+(a[Math.min(k+1,a.length-1)]-a[k])*(r-k);};
const crps=(e,y)=>{let pair=0;for(let i=0;i<e.length;i++)for(let j=0;j<i;j++)pair+=Math.abs(e[i]-e[j]);return mean(e.map(x=>Math.abs(x-y)))-pair/e.length**2;};
const ar=(h,d)=>{assert.equal(h.length,240);assert(h.every(v=>Number.isFinite(v)&&v>=0));const z=h.map(Math.log1p),v=z.slice(d).map((x,i)=>x-z[i]),x=v.slice(0,-1),y=v.slice(1),mx=mean(x),my=mean(y),b=sum(x.map((a,i)=>(a-mx)*(y[i]-my)))/sum(x.map(a=>(a-mx)**2));return z[z.length-d]+my+b*(v.at(-1)-mx);};
const cache=new Map(),rows=[];
for(let t=240;t<804;t++){
  const p=[ar(q.slice(t-240,t),1),ar(q.slice(t-240,t),12)];cache.set(t,p);if(t<480)continue;
  const c=Array.from({length:20},(_,i)=>q[t-12*(i+1)]);
  const e=[0,1].map(j=>Array.from({length:20},(_,i)=>{const k=t-12*(i+1);return Math.max(0,Math.expm1(p[j]+Math.log1p(q[k])-cache.get(k)[j]));}));
  rows.push({year:1933+Math.floor(t/12),y:q[t],es:[[q[t-12]],[q[t-1]],c,e[0],e[1],[...c,...e[0],...e[1]]]});
}
assert.equal(rows.length,324);
const years=Array.from({length:27},(_,i)=>1973+i);
const byYear=years.map(y=>rows.filter(r=>r.year===y));
assert(byYear.every(a=>a.length===12));
const names=['seasonal_naive','monthly_naive','climatology','arima_110','sarima_100_010_12','equal_weight_mixture'];
const near=(a,b)=>assert(Math.abs(a-b)<0.00003,`oracle mismatch: ${a} vs ${b}`);
const hits=(e,y,alpha)=>Number(quant(e,alpha/2)<=y&&y<=quant(e,1-alpha/2));
const stats=byYear.map(rs=>names.map((_,j)=>[mean(rs.map(r=>crps(r.es[j],r.y))),mean(rs.map(r=>hits(r.es[j],r.y,.2))),mean(rs.map(r=>hits(r.es[j],r.y,.05)))]));
function draws(n,L){
  let state=91718+L;const out=[];
  for(let b=0;b<4000;b++){let idx=[];while(idx.length<n){state=(state*48271)%2147483647;const s=Math.floor(state*(n-L+1)/2147483647);for(let i=0;i<L&&idx.length<n;i++)idx.push(s+i);}out.push(idx);}return out;
}
function compare(v,actual,idx,adjusted=false){
  near(mean(v),actual.mean_crps_difference);
  const a=idx.map(d=>mean(d.map(i=>v[i])));
  near(quant(a,.025),actual.percentile_95[0]);near(quant(a,.975),actual.percentile_95[1]);
  if(adjusted){near(quant(a,.005),actual.percentile_99_bonferroni_nominal_five_comparisons[0]);near(quant(a,.995),actual.percentile_99_bonferroni_nominal_five_comparisons[1]);}
}
for(const L of [1,3,5]){
  const idx=draws(27,L),actual=report.bootstrap.results[String(L)];
  for(const j of [0,1,3,4,5])compare(stats.map(x=>x[j][0]-x[2][0]),actual.paired_crps_contrasts[names[j]],idx,true);
  for(const j of [2,3,4,5]){
    for(const [k,metric] of [[1,'coverage80'],[2,'coverage95']]){
      const values=stats.map(x=>x[j][k]),b=idx.map(d=>mean(d.map(i=>values[i]))),a=actual.coverage_uncertainty[names[j]][metric];
      near(mean(values),a.observed);near(quant(b,.025),a.percentile_95[0]);near(quant(b,.975),a.percentile_95[1]);
    }
  }
}
const grid=[];for(let c=4;c>=0;c--)for(let a=4-c;a>=0;a--)grid.push([c,a,4-c-a]);
const mix=(r,w)=>w.flatMap((n,i)=>Array.from({length:n},()=>r.es[i+2]).flat());
const losses=byYear.map(rs=>grid.map(w=>mean(rs.map(r=>crps(mix(r,w),r.y)))));
const outer=[],outerRows=[];
for(let i=10;i<27;i++){
  const v=grid.map((_,j)=>mean(losses.slice(i-10,i).map(a=>a[j]))),w=grid[v.indexOf(Math.min(...v))];
  assert.deepEqual(w,report.adaptive_mixture.selections_by_year[String(years[i])]);
  const rs=byYear[i].map(r=>({y:r.y,es:[r.es[2],r.es[5],mix(r,w)]}));
  outerRows.push(...rs);
  outer.push([1,2].map(j=>mean(rs.map(r=>crps(r.es[j],r.y)-crps(r.es[0],r.y)))));
}
assert.equal(outerRows.length,204);
for(const [j,m] of ['climatology','equal_weight_mixture','adaptive_grid_mixture'].entries()){
  near(mean(outerRows.map(r=>crps(r.es[j],r.y))),report.adaptive_mixture.scores[m].crps);
  near(mean(outerRows.map(r=>hits(r.es[j],r.y,.2))),report.adaptive_mixture.scores[m].coverage80);
}
for(const L of [1,3,5]){
  const idx=draws(17,L);
  for(const [j,m] of ['equal_weight_mixture','adaptive_grid_mixture'].entries()){
    compare(outer.map(x=>x[j]),report.adaptive_mixture.paired_bootstrap_exploratory[String(L)][m],idx);
  }
}
console.log('V918_INDEPENDENT_JS_ORACLE_PASS: paired intervals, coverage and outer weight selections');
