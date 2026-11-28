"""Daejeon retrospective transaction study, historical MOLIT archive (2020-04 snapshot).
No network except the pinned public archives; no keys. All amounts in KRW 10,000."""
import csv, json, math, os, re, statistics as st, subprocess, hashlib, urllib.request, urllib.parse, html, zipfile, shutil, zlib
from pathlib import Path
from collections import defaultdict, Counter
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'output'; OUT.mkdir(exist_ok=True)
WORK=ROOT/'work'; WORK.mkdir(exist_ok=True)
BASE='https://raw.githubusercontent.com/vuski/RealEstateTransactionKorea/master/data/'
FILES={'아파트 매매.z01':(94371840,'be07b377e1ad2ca440978b4b62f00c247d3074d2'),'아파트 매매.zip':(39663983,'769e3873c5381b5d20b16f03463253de6c8fc443')}
def check(p,n,sha):
    if not p.exists() or p.stat().st_size!=n:return False
    h=hashlib.sha1(('blob %s\0'%n).encode())
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1048576),b''):h.update(b)
    return h.hexdigest()==sha
def archive():
    for name,(n,sha) in FILES.items():
        p=WORK/name
        if not check(p,n,sha):
            print('Downloading',name,flush=True)
            subprocess.run(['curl','-fL','--retry','3','--max-time','300',BASE+urllib.parse.quote(name),'-o',str(p)],check=True)
        if not check(p,n,sha):raise ValueError('archive hash mismatch '+name)
    full=WORK/'merged.zip'; dest=WORK/'extracted';dest.mkdir(exist_ok=True)
    subprocess.run(['zip','-s','0',str(WORK/'아파트 매매.zip'),'--out',str(full)],check=True)
    proc=subprocess.run(['unzip','-oq',str(full),'-d',str(dest)],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    if proc.returncode not in (0,1):raise RuntimeError('unzip failed '+str(proc.returncode))
    # Old ZIP directory encoding differs from local names; independently verify every month by CRC.
    def month(s):
        m=re.search(r'(20[0-9]{4})\\.tsv
    return dest
def fnum(s):return float(s.strip().replace(',',''))
def parse(dest):
    quality=Counter();groups=defaultdict(list);seen=Counter(); annual=Counter();bydistrict=Counter(); raw=OUT/'daejeon_trades.csv'
    with raw.open('w',encoding='utf-8-sig',newline='') as w:
      writer=csv.writer(w);writer.writerow(['district','dong','name','lot','area','floor','built','year','month','day','price'])
      for p in sorted(dest.rglob('*')):
        if not p.is_file() or p.suffix.lower() not in ('.tsv','.txt','.csv'):continue
        for enc in ['utf-8-sig','cp949']:
          try:
            with p.open(encoding=enc) as f:f.read(30000)
            break
          except UnicodeError:continue
        else:raise ValueError('unknown encoding '+str(p))
        with p.open(encoding=enc,newline='') as f:
          for line in f:
            if '시군구' in line and '거래금액' in line:break
          else:continue
          delim='\t' if '\t' in line else ','; fields=[x.strip() for x in next(csv.reader([line],delimiter=delim))]
          idx={k:i for i,k in enumerate(fields)}; print('Input',p.name,'columns',fields,flush=True)
          def get(row,*keys):
            for k in keys:
              if k in idx and idx[k]<len(row):return row[idx[k]].strip()
            for k in keys:
              for a,i in idx.items():
                if a.startswith(k) and i<len(row):return row[i].strip()
            return ''
          for row in csv.reader(f,delimiter=delim):
            addr=get(row,'시군구')
            if not addr.startswith('대전'):continue
            quality['daejeon_raw']+=1
            try:
              parts=addr.split();district=parts[1];dong=' '.join(parts[2:]);name=get(row,'단지명','아파트');lot=get(row,'번지','지번') or get(row,'본번')+'-'+get(row,'부번')
              area=fnum(get(row,'전용면적'));floor=int(fnum(get(row,'층')));built=int(fnum(get(row,'건축년도','건축연도')))
            except SyntaxError:raise
            except Exception:
              quality['invalid']+=1;continue
            try:
              ym=re.sub(r'[^0-9]','',get(row,'계약년월'));y=int(ym[:4]);m=int(ym[4:6]);d=int(fnum(get(row,'계약일')));price=fnum(get(row,'거래금액'))
              cancel=get(row,'해제사유발생일','해제여부','취소일')
              if cancel not in ('','-','N','0','없음'):quality['cancelled']+=1;continue
              if not (2006<=y<=2020 and 1<=m<=12 and 1<=d<=31 and 10<=area<=400 and 0<price and 1950<=built<=y and name and district in ('동구','중구','서구','유성구','대덕구') and dong):raise ValueError()
            except Exception:quality['invalid']+=1;continue
            # Identical visible rows may represent different units: do not remove.
            ident=(district,dong,name,lot,round(area,1),floor,built,y,m,d,price)
            seen[ident]+=1
            if seen[ident]>1:quality['identical_visible_rows']+=1
            writer.writerow(ident);annual[y]+=1;bydistrict[district]+=1
            if y>2019:continue
            tier=0 if floor<=1 else 1 if floor<=5 else 2 if floor<=10 else 3
            k=(district,dong,name,lot,round(area,1),tier,built)
            if m<=9:groups[(y,'signal',k)].append(price)
            if m>=11:groups[(y,'trade',k)].append(price)
    if sum(annual.values())<10000 or len([y for y in annual if annual[y]>1000])<10:raise ValueError('insufficient historical coverage '+str(annual))
    print('DATA',json.dumps({'counts':dict(annual),'districts':dict(bydistrict),'quality':dict(quality)},ensure_ascii=False),flush=True)
    return groups, annual, bydistrict, quality
def med(a):return st.median(a)
def avg(a):return sum(a)/len(a) if a else None
def building(k,y,cost):return cost*math.exp(-.025*(y-k[6])) # assumed nominal 10k KRW/m2, not measured
def evaluate(groups,cost=150,min_exit=1):
    yr={}; ranks=[]; cohort=[]; detail=[]
    for y in range(2006,2020):
      sig={k:(med(v),len(v)) for (yy,t,k),v in groups.items() if yy==y and t=='signal' and len(v)>=2}
      # Comparable peer value: equal weight by complex/size/floor cell.
      peers=defaultdict(list)
      for k,(p,n) in sig.items():
        region,dong,name,lot,a,tier,built=k; band=int(a//20)
        for key in [(region,dong,band,tier),(region,dong,band),(region,band,tier),(region,band)]:
          peers[key].append((k,p/a))
      rr=[]
      for k,(p,n) in sig.items():
        region,dong,name,lot,a,tier,built=k; band=int(a//20); complexid=k[:4]
        refs=[];scope=''
        for key,sc in [((region,dong,band,tier),'동·면적·층'),((region,dong,band),'동·면적'),((region,band,tier),'구·면적·층'),((region,band),'구·면적')]:
          refs=[(kk,v) for kk,v in peers[key] if kk[:4]!=complexid]
          if len(set(kk[:4] for kk,v in refs))>=3:scope=sc;break
        if not scope:continue
        b=building(k,y,cost)
        # Clipping only estimated peer land at zero; source is not observed land value.
        land=med([max(0,v-building(kk,y,cost)) for kk,v in refs])
        fair=(b+land)*a; base=med([v for kk,v in refs])*a
        entry=groups.get((y,'trade',k),[])
        rr.append(dict(k=k,year=y,signal=p,signal_count=n,fair=fair,base=base,building=b*a,land=land*a,discount=fair/p-1,base_discount=base/p-1,scope=scope,peers=len(set(kk[:4] for kk,v in refs)),entry=med(entry) if entry else None,entry_n=len(entry)))
      rr.sort(key=lambda r:r['discount'],reverse=True);yr[y]=len(rr)
      if not rr:continue
      n=max(1,math.ceil(.1*len(rr)));top={r['k'] for r in rr[:n]};base_top={r['k'] for r in sorted(rr,key=lambda r:r['base_discount'],reverse=True)[:n]}
      for r in rr:
        r['selected']=r['k'] in top;r['base_selected']=r['k'] in base_top
      ranks.extend(rr)
      for h in range(1,6):
        if y+h>2019:continue
        rows=[]
        for r in rr:
          ex=groups.get((y+h,'trade',r['k']),[])
          if r['entry'] and len(ex)>=min_exit:
            exit=med(ex);gross=exit/r['entry']-1;net=exit*.995/(r['entry']*1.015)-1
            rows.append((r,gross,net))
            if r['selected'] and cost==150 and min_exit==1:detail.append({'year':y,'horizon':h,'district':r['k'][0],'dong':r['k'][1],'name':r['k'][2],'area':r['k'][4],'discount':r['discount'],'entry':r['entry'],'exit':exit,'net':net})
        chosen=[(r,g,nr) for r,g,nr in rows if r['selected']];basechosen=[(r,g,nr) for r,g,nr in rows if r['base_selected']]
        c=avg([v[2] for v in chosen]);bm=avg([v[2] for v in rows]);bcmp=avg([v[2] for v in basechosen])
        cohort.append(dict(year=y,horizon=h,eligible=len(rr),selected=n,entry_available=sum(r['selected'] and r['entry'] is not None for r in rr),matched=len(chosen),benchmark_matched=len(rows),baseline_matched=len(basechosen),selected_net=c,selected_gross=avg([v[1] for v in chosen]),benchmark_net=bm,baseline_net=bcmp,excess=c-bm if c is not None and bm is not None else None,win_rate=avg([v[2]>0 for v in chosen])))
    summary=[]
    for h in range(1,6):
      cs=[c for c in cohort if c['horizon']==h and c['excess'] is not None]
      summary.append(dict(horizon=h,cohorts=len(cs),matched=sum(c['matched'] for c in cs),selected=sum(c['selected'] for c in cs),selected_net=avg([c['selected_net'] for c in cs]),benchmark_net=avg([c['benchmark_net'] for c in cs]),baseline_net=avg([c['baseline_net'] for c in cs if c['baseline_net'] is not None]),excess=avg([c['excess'] for c in cs]),positive_cohorts=sum(c['excess']>0 for c in cs),coverage=sum(c['matched'] for c in cs)/max(1,sum(c['selected'] for c in cs))))
    return summary,cohort,ranks,detail,yr
def main():
    dest=archive();groups,annual,bd,q=parse(dest)
    sensitivity={}
    for c,e in [(150,1),(100,1),(200,1),(150,2)]:
      s,co,r,d,yr=evaluate(groups,c,e);sensitivity[f'cost{c}_exit{e}']=s
      if c==150 and e==1:mainres=(s,co,r,d,yr)
    s,co,r,d,yr=mainres
    data={'source':'MOLIT 2020-04 historical archive via vuski/RealEstateTransactionKorea','period':'2006–2019 complete years; 2020 excluded from test','archive_sha':FILES,'annual':dict(annual),'districts':dict(bd),'quality':dict(q),'eligible_by_year':yr,'summary':s,'cohorts':co,'sensitivity':sensitivity,'latest_rankings':[dict(year=x['year'],district=x['k'][0],dong=x['k'][1],name=x['k'][2],area=x['k'][4],floor_tier=x['k'][5],built=x['k'][6],signal=x['signal'],fair=x['fair'],building=x['building'],land=x['land'],discount=x['discount'],peers=x['peers'],scope=x['scope'],entry=x['entry']) for x in r if x['year']==2019],'trade_details':d}
    (OUT/'result.json').write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    # A compact machine-readable result in the job log, without raw rows.
    compact={k:data[k] for k in ['source','period','annual','districts','quality','eligible_by_year','summary','sensitivity']}
    (OUT/'summary.json').write_text(json.dumps(compact,ensure_ascii=False,indent=2),encoding='utf-8')
    print('RESULT_JSON '+json.dumps(compact,ensure_ascii=False,separators=(',',':')),flush=True)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
      with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
        f.write('## Actual Daejeon historical transaction backtest\n\n| Years held | Selected net | Benchmark net | Excess | Coverage |\n|---|---:|---:|---:|---:|\n')
        for x in s:
          fmt=lambda v:'N/A' if v is None else f'{v*100:.2f}%'
          f.write(f"| {x['horizon']} | {fmt(x['selected_net'])} | {fmt(x['benchmark_net'])} | {fmt(x['excess'])} | {fmt(x['coverage'])} |\n")
    # UI source is colocated and receives real measured results.
    template=ROOT/'index.template.html'
    if template.exists():
      (OUT/'index.html').write_text(template.read_text(encoding='utf-8').replace('__RESULT_JSON__',json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')),encoding='utf-8')
if __name__=='__main__':main()
,s,re.I);return m.group(1) if m else None
    with zipfile.ZipFile(full) as z:
        expected={month(i.filename):(i.CRC,i.file_size) for i in z.infolist() if month(i.filename)}
    verified=set()
    for p in dest.rglob('*.tsv'):
        m=month(p.name)
        if m not in expected:continue
        crc=0
        with p.open('rb') as f:
            for b in iter(lambda:f.read(1048576),b''):crc=zlib.crc32(b,crc)
        if (crc,p.stat().st_size)!=expected[m]:raise ValueError('CRC/size mismatch '+m)
        verified.add(m)
    if verified!=set(expected) or len(verified)<168:raise ValueError('archive month missing: '+str(set(expected)-verified))
    print('CRC-verified archive extracted',len(verified),'months',flush=True)
    return dest
def fnum(s):return float(s.strip().replace(',',''))
def parse(dest):
    quality=Counter();groups=defaultdict(list);seen=Counter(); annual=Counter();bydistrict=Counter(); raw=OUT/'daejeon_trades.csv'
    with raw.open('w',encoding='utf-8-sig',newline='') as w:
      writer=csv.writer(w);writer.writerow(['district','dong','name','lot','area','floor','built','year','month','day','price'])
      for p in sorted(dest.rglob('*')):
        if not p.is_file() or p.suffix.lower() not in ('.tsv','.txt','.csv'):continue
        for enc in ['utf-8-sig','cp949']:
          try:
            with p.open(encoding=enc) as f:f.read(30000)
            break
          except UnicodeError:continue
        else:raise ValueError('unknown encoding '+str(p))
        with p.open(encoding=enc,newline='') as f:
          for line in f:
            if '시군구' in line and '거래금액' in line:break
          else:continue
          delim='\t' if '\t' in line else ','; fields=[x.strip() for x in next(csv.reader([line],delimiter=delim))]
          idx={k:i for i,k in enumerate(fields)}; print('Input',p.name,'columns',fields,flush=True)
          def get(row,*keys):
            for k in keys:
              if k in idx and idx[k]<len(row):return row[idx[k]].strip()
            for k in keys:
              for a,i in idx.items():
                if a.startswith(k) and i<len(row):return row[i].strip()
            return ''
          for row in csv.reader(f,delimiter=delim):
            addr=get(row,'시군구')
            if not addr.startswith('대전'):continue
            quality['daejeon_raw']+=1
            try:
              parts=addr.split();district=parts[1];dong=' '.join(parts[2:]);name=get(row,'단지명','아파트');lot=get(row,'번지','지번') or get(row,'본번')+'-'+get(row,'부번')
              area=fnum(get(row,'전용면적'));floor=int(fnum(get(row,'층')));built=int(fnum(get(row,'건축년도','건축연도')))
            except SyntaxError:raise
            except Exception:
              quality['invalid']+=1;continue
            try:
              ym=re.sub(r'[^0-9]','',get(row,'계약년월'));y=int(ym[:4]);m=int(ym[4:6]);d=int(fnum(get(row,'계약일')));price=fnum(get(row,'거래금액'))
              cancel=get(row,'해제사유발생일','해제여부','취소일')
              if cancel not in ('','-','N','0','없음'):quality['cancelled']+=1;continue
              if not (2006<=y<=2020 and 1<=m<=12 and 1<=d<=31 and 10<=area<=400 and 0<price and 1950<=built<=y and name and district in ('동구','중구','서구','유성구','대덕구') and dong):raise ValueError()
            except Exception:quality['invalid']+=1;continue
            # Identical visible rows may represent different units: do not remove.
            ident=(district,dong,name,lot,round(area,1),floor,built,y,m,d,price)
            seen[ident]+=1
            if seen[ident]>1:quality['identical_visible_rows']+=1
            writer.writerow(ident);annual[y]+=1;bydistrict[district]+=1
            if y>2019:continue
            tier=0 if floor<=1 else 1 if floor<=5 else 2 if floor<=10 else 3
            k=(district,dong,name,lot,round(area,1),tier,built)
            if m<=9:groups[(y,'signal',k)].append(price)
            if m>=11:groups[(y,'trade',k)].append(price)
    if sum(annual.values())<10000 or len([y for y in annual if annual[y]>1000])<10:raise ValueError('insufficient historical coverage '+str(annual))
    print('DATA',json.dumps({'counts':dict(annual),'districts':dict(bydistrict),'quality':dict(quality)},ensure_ascii=False),flush=True)
    return groups, annual, bydistrict, quality
def med(a):return st.median(a)
def avg(a):return sum(a)/len(a) if a else None
def building(k,y,cost):return cost*math.exp(-.025*(y-k[6])) # assumed nominal 10k KRW/m2, not measured
def evaluate(groups,cost=150,min_exit=1):
    yr={}; ranks=[]; cohort=[]; detail=[]
    for y in range(2006,2020):
      sig={k:(med(v),len(v)) for (yy,t,k),v in groups.items() if yy==y and t=='signal' and len(v)>=2}
      # Comparable peer value: equal weight by complex/size/floor cell.
      peers=defaultdict(list)
      for k,(p,n) in sig.items():
        region,dong,name,lot,a,tier,built=k; band=int(a//20)
        for key in [(region,dong,band,tier),(region,dong,band),(region,band,tier),(region,band)]:
          peers[key].append((k,p/a))
      rr=[]
      for k,(p,n) in sig.items():
        region,dong,name,lot,a,tier,built=k; band=int(a//20); complexid=k[:4]
        refs=[];scope=''
        for key,sc in [((region,dong,band,tier),'동·면적·층'),((region,dong,band),'동·면적'),((region,band,tier),'구·면적·층'),((region,band),'구·면적')]:
          refs=[(kk,v) for kk,v in peers[key] if kk[:4]!=complexid]
          if len(set(kk[:4] for kk,v in refs))>=3:scope=sc;break
        if not scope:continue
        b=building(k,y,cost)
        # Clipping only estimated peer land at zero; source is not observed land value.
        land=med([max(0,v-building(kk,y,cost)) for kk,v in refs])
        fair=(b+land)*a; base=med([v for kk,v in refs])*a
        entry=groups.get((y,'trade',k),[])
        rr.append(dict(k=k,year=y,signal=p,signal_count=n,fair=fair,base=base,building=b*a,land=land*a,discount=fair/p-1,base_discount=base/p-1,scope=scope,peers=len(set(kk[:4] for kk,v in refs)),entry=med(entry) if entry else None,entry_n=len(entry)))
      rr.sort(key=lambda r:r['discount'],reverse=True);yr[y]=len(rr)
      if not rr:continue
      n=max(1,math.ceil(.1*len(rr)));top={r['k'] for r in rr[:n]};base_top={r['k'] for r in sorted(rr,key=lambda r:r['base_discount'],reverse=True)[:n]}
      for r in rr:
        r['selected']=r['k'] in top;r['base_selected']=r['k'] in base_top
      ranks.extend(rr)
      for h in range(1,6):
        if y+h>2019:continue
        rows=[]
        for r in rr:
          ex=groups.get((y+h,'trade',r['k']),[])
          if r['entry'] and len(ex)>=min_exit:
            exit=med(ex);gross=exit/r['entry']-1;net=exit*.995/(r['entry']*1.015)-1
            rows.append((r,gross,net))
            if r['selected'] and cost==150 and min_exit==1:detail.append({'year':y,'horizon':h,'district':r['k'][0],'dong':r['k'][1],'name':r['k'][2],'area':r['k'][4],'discount':r['discount'],'entry':r['entry'],'exit':exit,'net':net})
        chosen=[(r,g,nr) for r,g,nr in rows if r['selected']];basechosen=[(r,g,nr) for r,g,nr in rows if r['base_selected']]
        c=avg([v[2] for v in chosen]);bm=avg([v[2] for v in rows]);bcmp=avg([v[2] for v in basechosen])
        cohort.append(dict(year=y,horizon=h,eligible=len(rr),selected=n,entry_available=sum(r['selected'] and r['entry'] is not None for r in rr),matched=len(chosen),benchmark_matched=len(rows),baseline_matched=len(basechosen),selected_net=c,selected_gross=avg([v[1] for v in chosen]),benchmark_net=bm,baseline_net=bcmp,excess=c-bm if c is not None and bm is not None else None,win_rate=avg([v[2]>0 for v in chosen])))
    summary=[]
    for h in range(1,6):
      cs=[c for c in cohort if c['horizon']==h and c['excess'] is not None]
      summary.append(dict(horizon=h,cohorts=len(cs),matched=sum(c['matched'] for c in cs),selected=sum(c['selected'] for c in cs),selected_net=avg([c['selected_net'] for c in cs]),benchmark_net=avg([c['benchmark_net'] for c in cs]),baseline_net=avg([c['baseline_net'] for c in cs if c['baseline_net'] is not None]),excess=avg([c['excess'] for c in cs]),positive_cohorts=sum(c['excess']>0 for c in cs),coverage=sum(c['matched'] for c in cs)/max(1,sum(c['selected'] for c in cs))))
    return summary,cohort,ranks,detail,yr
def main():
    dest=archive();groups,annual,bd,q=parse(dest)
    sensitivity={}
    for c,e in [(150,1),(100,1),(200,1),(150,2)]:
      s,co,r,d,yr=evaluate(groups,c,e);sensitivity[f'cost{c}_exit{e}']=s
      if c==150 and e==1:mainres=(s,co,r,d,yr)
    s,co,r,d,yr=mainres
    data={'source':'MOLIT 2020-04 historical archive via vuski/RealEstateTransactionKorea','period':'2006–2019 complete years; 2020 excluded from test','archive_sha':FILES,'annual':dict(annual),'districts':dict(bd),'quality':dict(q),'eligible_by_year':yr,'summary':s,'cohorts':co,'sensitivity':sensitivity,'latest_rankings':[dict(year=x['year'],district=x['k'][0],dong=x['k'][1],name=x['k'][2],area=x['k'][4],floor_tier=x['k'][5],built=x['k'][6],signal=x['signal'],fair=x['fair'],building=x['building'],land=x['land'],discount=x['discount'],peers=x['peers'],scope=x['scope'],entry=x['entry']) for x in r if x['year']==2019],'trade_details':d}
    (OUT/'result.json').write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    # A compact machine-readable result in the job log, without raw rows.
    compact={k:data[k] for k in ['source','period','annual','districts','quality','eligible_by_year','summary','sensitivity']}
    (OUT/'summary.json').write_text(json.dumps(compact,ensure_ascii=False,indent=2),encoding='utf-8')
    print('RESULT_JSON '+json.dumps(compact,ensure_ascii=False,separators=(',',':')),flush=True)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
      with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:
        f.write('## Actual Daejeon historical transaction backtest\n\n| Years held | Selected net | Benchmark net | Excess | Coverage |\n|---|---:|---:|---:|---:|\n')
        for x in s:
          fmt=lambda v:'N/A' if v is None else f'{v*100:.2f}%'
          f.write(f"| {x['horizon']} | {fmt(x['selected_net'])} | {fmt(x['benchmark_net'])} | {fmt(x['excess'])} | {fmt(x['coverage'])} |\n")
    # UI source is colocated and receives real measured results.
    template=ROOT/'index.template.html'
    if template.exists():
      (OUT/'index.html').write_text(template.read_text(encoding='utf-8').replace('__RESULT_JSON__',json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')),encoding='utf-8')
if __name__=='__main__':main()
