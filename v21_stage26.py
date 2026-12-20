#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 26: prospective monitor for the preregistered +1 heuristic.

One row per match/snapshot. Snapshot must be captured T-60 +/- tolerance,
strictly before kickoff, and after preregistration. Results may be blank until settled.
This is a research monitor, not a betting recommender.
"""
import argparse, csv, hashlib, json, math
from datetime import datetime, timezone, timedelta
from pathlib import Path
from collections import defaultdict

LABELS={'让胜':'HOME_WIN','让平':'DRAW','让负':'AWAY_WIN','HOME_WIN':'HOME_WIN','DRAW':'DRAW','AWAY_WIN':'AWAY_WIN'}
REQ=['match_id','kickoff_at','odds_captured_at','odds_source','home','away','handicap_line','home_win_1x2','draw_1x2','handicap_home_win_odds','handicap_draw_odds','handicap_away_win_odds','settlement_label']

def dt(s):
    x=datetime.fromisoformat(str(s).replace('Z','+00:00'))
    if x.tzinfo is None or x.utcoffset() is None: raise ValueError('时间必须包含时区')
    return x.astimezone(timezone.utc)

def fnum(x,name):
    v=float(x)
    if not math.isfinite(v) or v<=1: raise ValueError(f'{name}必须是大于1的有限十进制赔率')
    return v

def evaluate(input_csv, config_json, tolerance_minutes=5):
    raw=Path(config_json).read_bytes(); cfg=json.loads(raw.decode('utf-8'))
    if cfg.get('rule_id')!='USER_HOME_PLUS1_HEURISTIC_V1' or cfg.get('target')!='HOME_WIN': raise ValueError('规则配置不匹配')
    registered=dt(cfg['registered_at'])
    bands=cfg['bands']
    for k in ('home_win_1x2','draw_1x2','handicap_home_win'):
        lo,hi=float(bands[k]['min']),float(bands[k]['max'])
        if not (1<lo<=hi and math.isfinite(lo) and math.isfinite(hi)): raise ValueError(f'{k}区间非法')
    if not 0<=tolerance_minutes<=30: raise ValueError('tolerance_minutes范围0到30')
    records=[]; excluded=[]; seen=set()
    with open(input_csv,newline='',encoding='utf-8-sig') as fp:
        reader=csv.DictReader(fp)
        missing=[x for x in REQ if x not in (reader.fieldnames or [])]
        if missing: raise ValueError('CSV缺少字段: '+','.join(missing))
        for n,r in enumerate(reader,2):
            mid=(r.get('match_id') or '').strip()
            try:
                if not mid: raise ValueError('match_id为空')
                if mid in seen: raise ValueError('同一match_id重复；每场只允许一条锁定快照')
                seen.add(mid)
                kick=dt(r['kickoff_at']); captured=dt(r['odds_captured_at'])
                if kick<=registered: raise ValueError('开球时间不晚于预注册时间')
                if captured>=kick: raise ValueError('赔率快照必须早于开球')
                # Require the captured snapshot itself to be within T-60 +/- tolerance.
                delta=abs((captured-(kick-timedelta(minutes=60))).total_seconds())/60
                if delta>tolerance_minutes: raise ValueError(f'快照不在T-60±{tolerance_minutes}分钟内（偏差{delta:.2f}分钟）')
                if not (r.get('odds_source') or '').strip(): raise ValueError('odds_source为空')
                line=float(r['handicap_line'])
                h=fnum(r['home_win_1x2'],'home_win_1x2'); d=fnum(r['draw_1x2'],'draw_1x2')
                ho=fnum(r['handicap_home_win_odds'],'handicap_home_win_odds')
                hd=fnum(r['handicap_draw_odds'],'handicap_draw_odds'); ha=fnum(r['handicap_away_win_odds'],'handicap_away_win_odds')
                inv=[1/ho,1/hd,1/ha]; over=sum(inv); fair=inv[0]/over
                trigger=(abs(line-1.0)<1e-9 and float(bands['home_win_1x2']['min'])<=h<=float(bands['home_win_1x2']['max']) and float(bands['draw_1x2']['min'])<=d<=float(bands['draw_1x2']['max']) and float(bands['handicap_home_win']['min'])<=ho<=float(bands['handicap_home_win']['max']))
                labelraw=(r.get('settlement_label') or '').strip()
                if labelraw and labelraw not in LABELS: raise ValueError('settlement_label非法')
                label=LABELS.get(labelraw)
                net=None if not label or not trigger else (ho-1 if label=='HOME_WIN' else -1.0)
                records.append({'line':n,'match_id':mid,'kickoff_at':kick.isoformat(),'odds_captured_at':captured.isoformat(),'snapshot_tminus60_deviation_min':round(delta,3),'odds_source':r['odds_source'],'home':r['home'],'away':r['away'],'handicap_line':line,'triggered':trigger,'settlement':label,'handicap_home_win_odds':ho,'market_handicap_home_win_fair_probability':fair,'handicap_overround':over,'net_units_if_triggered':net})
            except Exception as e: excluded.append({'line':n,'match_id':mid,'reason':str(e)})
    eligible=len(records); triggered=[x for x in records if x['triggered']]; settled=[x for x in triggered if x['settlement']]
    wins=sum(x['settlement']=='HOME_WIN' for x in settled); n=len(settled)
    net=sum(x['net_units_if_triggered'] for x in settled)
    market_mean=sum(x['market_handicap_home_win_fair_probability'] for x in settled)/n if n else None
    hit=wins/n if n else None
    # Binary Brier score for market fair probability on triggered settled cases.
    brier=sum((x['market_handicap_home_win_fair_probability']-(1 if x['settlement']=='HOME_WIN' else 0))**2 for x in settled)/n if n else None
    day_groups=defaultdict(list)
    for x in settled: day_groups[x['kickoff_at'][:10]].append(x['net_units_if_triggered'])
    report={'schema':'V21_STAGE26_FORWARD_MONITOR_V1','rule_id':cfg['rule_id'],'registered_at':cfg['registered_at'],'config_sha256':hashlib.sha256(raw).hexdigest(),'target':'竞彩让球胜平负让胜','snapshot_policy':{'required_capture_timing':'T-60','tolerance_minutes':tolerance_minutes,'capture_must_precede_kickoff':True,'one_locked_snapshot_per_match':True},'counts':{'eligible_post_registration_matches':eligible,'triggered_matches':len(triggered),'triggered_settled_matches':n,'triggered_unsettled_matches':len(triggered)-n,'excluded_rows':len(excluded),'settlement_date_clusters':len(day_groups)},'metrics_on_triggered_settled':{'hit_rate':hit,'flat_stake_roi':net/n if n else None,'net_units':net,'mean_market_fair_probability':market_mean,'hit_rate_minus_market_probability':hit-market_mean if n and market_mean is not None else None,'market_binary_brier':brier},'records':records,'excluded_rows':excluded,'limitations':['仅对预注册之后开球且符合快照闸门的比赛计入正式前瞻样本。','每场只接受一条锁定快照；不得挑选赛后更有利的快照替换。','市场基准为同一快照下竞彩让球胜平负三项赔率倒数归一化概率，不等同于独立模型预测。','目前不计算显著性结论；小样本的命中率、ROI及市场差值高度不稳定。','ROI为固定1单位理论平注，未计税费、限额、滑点、拒单和真实可成交性。','必须核验供应商、盘口符号、赔率来源及赛果；本工具不能证明外部数据真实。','只做监测与研究，不输出投注建议。']}
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--input',required=True); p.add_argument('--config',default='examples/heuristic_bands.user_confirmed_v1.json'); p.add_argument('--out',required=True); p.add_argument('--tolerance-minutes',type=int,default=5); a=p.parse_args()
    result=evaluate(a.input,a.config,a.tolerance_minutes); out=Path(a.out); out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'status':'MONITORED','output':str(out.resolve()),'counts':result['counts'],'metrics':result['metrics_on_triggered_settled']},ensure_ascii=False,indent=2))
if __name__=='__main__': main()
