#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stages 27-32: append-only prospective ledger, settlement and research reports."""
import argparse, csv, hashlib, json, math, random
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

GENESIS = '0' * 64
LABELS = {'让胜':'HOME_WIN','让平':'DRAW','让负':'AWAY_WIN','HOME_WIN':'HOME_WIN','DRAW':'DRAW','AWAY_WIN':'AWAY_WIN'}

def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))

def digest(obj):
    return hashlib.sha256(canonical(obj).encode('utf-8')).hexdigest()

def read_events(path):
    p=Path(path)
    if not p.exists(): return []
    out=[]
    for i,line in enumerate(p.read_text(encoding='utf-8').splitlines(),1):
        if not line.strip(): continue
        try: out.append(json.loads(line))
        except Exception as e: raise ValueError(f'台账第{i}行JSON损坏: {e}')
    return out

def verify_ledger(path):
    events=read_events(path); prev=GENESIS; seen_event=set(); state={}
    for i,e in enumerate(events,1):
        supplied=e.get('event_hash'); payload={k:v for k,v in e.items() if k!='event_hash'}
        if e.get('prev_hash')!=prev: raise ValueError(f'第{i}条prev_hash不匹配')
        actual=digest(payload)
        if supplied!=actual: raise ValueError(f'第{i}条event_hash不匹配')
        if supplied in seen_event: raise ValueError(f'第{i}条事件哈希重复')
        seen_event.add(supplied); prev=supplied
        mid=e.get('match_id'); typ=e.get('event_type')
        if typ=='LOCK':
            if mid in state: raise ValueError(f'比赛{mid}重复锁定')
            state[mid]={'lock':e,'settlement':None}
        elif typ=='SETTLE':
            if mid not in state: raise ValueError(f'比赛{mid}尚未锁定')
            if state[mid]['settlement'] is not None: raise ValueError(f'比赛{mid}重复结算')
            state[mid]['settlement']=e
        else: raise ValueError(f'第{i}条事件类型非法')
    return {'valid':True,'events':len(events),'matches_locked':len(state),'matches_settled':sum(v['settlement'] is not None for v in state.values()),'head_hash':prev,'state':state}

def append_event(path, payload):
    p=Path(path); p.parent.mkdir(parents=True,exist_ok=True)
    v=verify_ledger(p); event={**payload,'prev_hash':v['head_hash']}; event['event_hash']=digest(event)
    # Append exactly one newline-delimited canonical event. Existing events are never rewritten.
    with p.open('a',encoding='utf-8',newline='') as f: f.write(canonical(event)+'\n'); f.flush()
    return event

def lock_report(report_path, ledger_path):
    r=json.loads(Path(report_path).read_text(encoding='utf-8'))
    config_hash=r['config_sha256']; count=0
    for rec in r.get('records',[]):
        payload={'event_type':'LOCK','recorded_at':datetime.now(timezone.utc).isoformat(),'match_id':rec['match_id'],'config_sha256':config_hash,'rule_id':r['rule_id'],'record':rec}
        append_event(ledger_path,payload); count+=1
    return {'locked':count,'ledger':str(Path(ledger_path).resolve()),'verification':{k:v for k,v in verify_ledger(ledger_path).items() if k!='state'}}

def settle_match(ledger_path, match_id, label, source, settled_at=None):
    label=LABELS.get(label)
    if not label: raise ValueError('赛果必须为让胜/让平/让负')
    v=verify_ledger(ledger_path); state=v['state']
    if match_id not in state: raise ValueError('找不到已锁定比赛')
    if state[match_id]['settlement'] is not None: raise ValueError('该比赛已结算，禁止覆盖')
    if not source.strip(): raise ValueError('赛果来源不能为空')
    t=settled_at or datetime.now(timezone.utc).isoformat()
    # Validate timestamp and normalize to UTC.
    d=datetime.fromisoformat(t.replace('Z','+00:00'))
    if d.tzinfo is None: raise ValueError('结算时间必须包含时区')
    t=d.astimezone(timezone.utc).isoformat()
    return append_event(ledger_path,{'event_type':'SETTLE','recorded_at':t,'match_id':match_id,'settlement_label':label,'settlement_source':source.strip()})

def wilson(k,n,z=1.959963984540054):
    if n==0:return None
    p=k/n; den=1+z*z/n; center=(p+z*z/(2*n))/den; half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return [max(0,center-half),min(1,center+half)]

def cluster_bootstrap(rows, metric, reps=3000, seed=20261220):
    groups=defaultdict(list)
    for r in rows: groups[r['kickoff_at'][:10]].append(r)
    keys=list(groups)
    if len(keys)<2:return None
    rng=random.Random(seed); vals=[]
    for _ in range(reps):
        sample=[]
        for _ in keys: sample.extend(groups[rng.choice(keys)])
        vals.append(metric(sample))
    vals.sort()
    return [vals[int(.025*(len(vals)-1))],vals[int(.975*(len(vals)-1))]]

def make_report(ledger_path, out_path=None):
    v=verify_ledger(ledger_path); rows=[]
    for mid,s in v['state'].items():
        lock=s['lock']; rec=lock['record']; se=s['settlement']
        if se:
            rec={**rec,'settlement':se['settlement_label'],'settlement_source':se['settlement_source'],'settled_at':se['recorded_at']}
            if rec.get('triggered'):
                o=float(rec['handicap_home_win_odds']); rec['net_units']=o-1 if rec['settlement']=='HOME_WIN' else -1.0
                rec['market_p']=float(rec['market_handicap_home_win_fair_probability'])
                rec['outcome']=1 if rec['settlement']=='HOME_WIN' else 0
                rows.append(rec)
    n=len(rows); wins=sum(r['outcome'] for r in rows); net=sum(r['net_units'] for r in rows)
    hit=wins/n if n else None; roi=net/n if n else None
    meanp=sum(r['market_p'] for r in rows)/n if n else None
    brier=sum((r['market_p']-r['outcome'])**2 for r in rows)/n if n else None
    eps=1e-15
    logloss=sum(-(r['outcome']*math.log(max(eps,min(1-eps,r['market_p'])))+(1-r['outcome'])*math.log(max(eps,min(1-eps,1-r['market_p'])))) for r in rows)/n if n else None
    roi_ci=cluster_bootstrap(rows,lambda x:sum(r['net_units'] for r in x)/len(x))
    diff_ci=cluster_bootstrap(rows,lambda x:sum(r['outcome']-r['market_p'] for r in x)/len(x))
    by_source=defaultdict(list)
    for r in rows: by_source[r['odds_source']].append(r)
    report={'schema':'V21_FORWARD_RESEARCH_REPORT_V1','ledger_verification':{k:x for k,x in v.items() if k!='state'},'sample':{'locked_matches':len(v['state']),'settled_matches':v['matches_settled'],'triggered_settled_matches':n,'triggered_wins':wins,'triggered_losses':n-wins,'settlement_day_clusters':len(set(r['kickoff_at'][:10] for r in rows))},'rule_metrics':{'hit_rate':hit,'hit_rate_wilson_95':wilson(wins,n),'flat_stake_roi':roi,'net_units':net,'roi_day_cluster_bootstrap_95':roi_ci,'mean_market_fair_probability':meanp,'hit_rate_minus_market_probability':hit-meanp if n else None,'hit_minus_market_day_cluster_bootstrap_95':diff_ci,'market_brier':brier,'market_logloss':logloss},'by_odds_source':{k:{'n':len(x),'hit_rate':sum(r['outcome'] for r in x)/len(x),'roi':sum(r['net_units'] for r in x)/len(x)} for k,x in by_source.items()},'interpretation':{'status':'NO_FORMAL_CONCLUSION','minimum_review_milestones':{'initial_review':300,'enhanced_review':500},'warning':'300/500是复核节点，不是显著性保证；若样本聚类或触发率低，仍可能缺乏统计功效。','market_comparison':'市场去水概率仅为同一快照的基准，不是独立模型。','costs':'ROI未扣税费、限额、滑点、拒单及成交差异。','scope':'只统计规则触发且已结算的预注册后样本；不触发比赛保留在锁定台账但不进入策略ROI。'},'records':rows}
    if out_path:
        p=Path(out_path); p.parent.mkdir(parents=True,exist_ok=True); p.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__); sp=p.add_subparsers(dest='cmd',required=True)
    a=sp.add_parser('lock'); a.add_argument('--report',required=True); a.add_argument('--ledger',required=True)
    b=sp.add_parser('settle'); b.add_argument('--ledger',required=True); b.add_argument('--match-id',required=True); b.add_argument('--label',required=True); b.add_argument('--source',required=True); b.add_argument('--settled-at')
    c=sp.add_parser('verify'); c.add_argument('--ledger',required=True)
    d=sp.add_parser('report'); d.add_argument('--ledger',required=True); d.add_argument('--out',required=True)
    x=p.parse_args()
    if x.cmd=='lock': result=lock_report(x.report,x.ledger)
    elif x.cmd=='settle': result={'event_hash':settle_match(x.ledger,x.match_id,x.label,x.source,x.settled_at)['event_hash']}
    elif x.cmd=='verify': result={k:v for k,v in verify_ledger(x.ledger).items() if k!='state'}
    else:
        r=make_report(x.ledger,x.out); result={'output':str(Path(x.out).resolve()),'sample':r['sample'],'metrics':r['rule_metrics']}
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__': main()
