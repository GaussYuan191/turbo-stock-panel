"""Summarize fixed-parameter replays without selecting winners or re-fitting regimes."""
import argparse
import csv
import json
from datetime import date
from pathlib import Path
from statistics import median


def fmt(x):
    return "—" if x is None else f"{x*100:+.2f}%"


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--original",type=Path,required=True)
    p.add_argument("--corrected",type=Path,required=True)
    p.add_argument("--index-dir",type=Path,required=True,help="TSP partitions for CSI300 close")
    p.add_argument("--out",type=Path,required=True,help="Destination for two new aggregate files")
    a=p.parse_args()
    import polars as pl
    proto=json.loads(Path(__file__).with_name("protocol.json").read_text())
    ids=proto["strategies"]
    windows=[k for k in proto["windows"] if "H" in k]
    index=pl.scan_parquet(sorted(a.index_dir.rglob("*.parquet")),hive_partitioning=False).filter(
        pl.col("symbol")=="000300.SH").select("date","close").collect().sort("date")
    if index["date"].n_unique()!=len(index):
        raise ValueError("Duplicate benchmark sessions; resolve conflicting source before running.")
    rows={}
    sig=None
    for ver,path in [("original",a.original),("corrected",a.corrected)]:
        for line in path.read_text(encoding="utf-8").splitlines():
            r=json.loads(line); key=(ver,r["window"],r["strategy"],r["slip"])
            if key in rows: raise ValueError(f"duplicate {key}")
            if sig is not None and sig!=r["protocol_sha256"]: raise ValueError("mixed research protocols")
            sig=r["protocol_sha256"]
            rows[key]=r
    required={(v,w,s,c)for v in ("original","corrected")for w in windows for s in ids for c in (15,45)}
    if set(rows)!=required: raise ValueError("Incomplete, extra or incompatible runs; not publishing figures.")
    regimes={}; observations=[]
    for w in windows:
        start=date.fromisoformat(proto["windows"][w][0])
        hist=index.filter(pl.col("date").cast(pl.Date)<start).tail(61)
        if hist.height!=61: raise ValueError("Cannot label a phase without past 61 index closes.")
        change=hist[-1,"close"]/hist[0,"close"]-1
        label="前期偏强" if change>.05 else "前期偏弱" if change<-.05 else "前期横盘"
        regimes[w]=label
        observations.append(f"{w} {fmt(change)}（{label}）")
        for ver in ("original","corrected"):
            for s in ids:
                for c in (15,45):
                    r=rows[ver,w,s,c]
                    r.update(version=ver,prior_phase=label,prior_60_return=change)
    dest=a.out;dest.mkdir(exist_ok=True,parents=True)
    with (dest/"rolling-528.csv").open("x",encoding="utf-8",newline="") as f:
        keys=("version","git","protocol_sha256","window","start","end","strategy","slip","status",
              "prior_phase","prior_60_return","source_sessions","benchmark_sessions","n_trades","win_rate",
              "total_return","benchmark","max_drawdown","first_equity_date","last_equity_date",
              "open_limit_source","open_limit_buy_known_rows","open_limit_total_rows","error")
        wr=csv.DictWriter(f,fieldnames=keys,extrasaction="ignore",lineterminator="\n")
        wr.writeheader();wr.writerows(rows[k]for k in sorted(rows))
    eligible=lambda r:r["status"]=="ok" and (r.get("n_trades") or 0)>0
    text=["# 11 个不重叠半年：固定规则的时间外推检查","",
          "2021H1 至 2026H1，12 策略 × 11 段 × 2 个版本 × 2 档成本，共 528 次原生调用。每段独立从 100 万开始，使用开始日前的指标历史作预热，整个实验不重选参数。这不是 11 个互相独立的新盲测，也不是一个连续投资账户。窗口内净值按首末记录；中间不计入的空仓、停牌、行情缺口不可推断为盈利。真实日级报价和公告财务源、名单偏差同主报告。", "",
          "### 新版逐项：所有 11 期都列入分母，不删除失败期","",
          "成本列为每侧滑点（另收佣金和卖出印花）。净胜笔数占比是按真实已平仓笔数加权，和赢利窗口比例不同；指数为沪深 300 价格指数。最大回撤为不同窗口各自回撤的最差值，不是把各段拼接后的累计回撤。","","|策略|有交易窗口/11|正收益/有效窗|胜指数/有效窗|15bp半年收益中位|最差半年净收益|最差窗内回撤|合计平仓笔数|平仓胜率约|45bp半年收益中位|","|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for sid in ids:
        rr=[rows["corrected",w,sid,15]for w in windows if eligible(rows["corrected",w,sid,15])]
        stressed=[rows["corrected",w,sid,45]["total_return"]for w in windows if eligible(rows["corrected",w,sid,45])]
        if not rr:
            text.append(f"|{sid}|0/11|—|—|—|—|—|0|—|—|");continue
        n=len(rr);ret=[r["total_return"] for r in rr];tr=sum(r["n_trades"] for r in rr)
        beats=[r for r in rr if r["benchmark"] is not None]
        text.append("|"+"|".join(map(str,[sid,f"{n}/11",f"{sum(x>0 for x in ret)}/{n}",
            f"{sum(r['total_return']>r['benchmark']for r in beats)}/{len(beats)}",fmt(median(ret)),fmt(min(ret)),
            fmt(min(r["max_drawdown"]for r in rr)),tr,fmt(sum(r["win_rate"]*r["n_trades"]for r in rr)/tr),
            fmt(median(stressed)) if stressed else "—"]))+"|")
    text+=["","### 原版与新版，同策略、同时间、同成本配对",""]
    for c in (15,45):
        pairs=[(rows["original",w,s,c],rows["corrected",w,s,c])for w in windows for s in ids
               if eligible(rows["original",w,s,c])and eligible(rows["corrected",w,s,c])]
        delta=[round(new["total_return"]-old["total_return"],7)for old,new in pairs]
        text.append(f"- 每侧 {c}bp：{len(delta)} 个可比格，新版更高 {sum(x>0 for x in delta)}、相同 {sum(x==0 for x in delta)}、更低 {sum(x<0 for x in delta)}。净收益差的中位值为 {median(delta)*100:+.2f} 个百分点；不能把这些相关格数当独立样本作显著性宣称。")
    for v in ("original","corrected"):
        n=sum(eligible(rows[v,w,s,c])for w in windows for s in ids for c in (15,45))
        text.append(f"- {v}：264 格中 {n} 格有平仓；其余 {264-n} 格的缺数/无信号原因逐行保留。")
    text+=["","### 快照时点可知的阶段标签（描述性）","",
           "固定口径：在每个测试段开始前，用沪深 300 已收盘的连续 61 个收盘价计算前 60 个交易日涨跌；>+5% 记前期偏强，<−5% 记前期偏弱，其余记横盘。它不等于下一段一定走牛/走熊；分组只用来检查，并未据收益重选阈值或分配仓位。","",
           "；".join(observations)+"。","","|按段首可知状态分组|半年窗口数|新版可比策略窗|正收益格|胜沪深300格|格净收益中位|","|---|---:|---:|---:|---:|---:|"]
    for label in ("前期偏强","前期横盘","前期偏弱"):
        ws=[w for w in windows if regimes[w]==label]
        xs=[rows["corrected",w,s,15]for w in ws for s in ids if eligible(rows["corrected",w,s,15])]
        text.append(f"|{label}|{len(ws)}|{len(xs)}|{sum(r['total_return']>0 for r in xs)}|{sum(r['benchmark'] is not None and r['total_return']>r['benchmark'] for r in xs)}|{fmt(median([r['total_return']for r in xs])) if xs else '—'}|")
    text+=["","偏强/偏弱半年段数量很少，且同段不同策略共享股票及行情。阶段赢家、未来最优配置与未来正收益都没有足够证据。完整数字：[rolling-528.csv](rolling-528.csv)。",""]
    with (dest/"rolling.md").open("x",encoding="utf-8") as f:f.write("\n".join(text))


if __name__=="__main__":
    main()
