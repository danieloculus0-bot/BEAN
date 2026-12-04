import json,sys,collections
rows=[json.loads(l) for f in sys.argv[1:] for l in open(f)]
agg=collections.defaultdict(lambda: collections.Counter())
for r in rows:
    k=(r["condition"],r["grammar"],r["arm"])
    for p in ("stream","holdout"):
        for m,v in r[p].items(): agg[k][p+"_"+m]+=v
    agg[k]["seeds"]+=1
for k in sorted(agg):
    c=agg[k]; print(k, "seeds",c["seeds"],"| holdout C/W/A",c["holdout_correct"],c["holdout_wrong"],c["holdout_abstain"],"| stream C/W/A",c["stream_correct"],c["stream_wrong"],c["stream_abstain"],"rev",c["stream_revisions"])
# per-seed identity for stationary
b={(r["condition"],r["grammar"],r["seed"]):r for r in rows if r["arm"]=="baseline_main"}
c={(r["condition"],r["grammar"],r["seed"]):r for r in rows if r["arm"]=="candidate"}
same=sum(b[k]["holdout"]==c[k]["holdout"] and b[k]["stream"]["correct"]==c[k]["stream"]["correct"] for k in b if k[0]=="stationary")
print("stationary seeds identical:",same,"/",sum(k[0]=="stationary" for k in b))
for cond in ("drift","stationary","false_label"):
    bw=sum(b[k]["holdout"]["wrong"] for k in b if k[0]==cond); cw=sum(c[k]["holdout"]["wrong"] for k in c if k[0]==cond)
    bc=sum(b[k]["holdout"]["correct"] for k in b if k[0]==cond); cc=sum(c[k]["holdout"]["correct"] for k in c if k[0]==cond)
    ba=sum(b[k]["holdout"]["abstain"] for k in b if k[0]==cond); ca=sum(c[k]["holdout"]["abstain"] for k in c if k[0]==cond)
    better=sum(c[k]["holdout"]["correct"]>b[k]["holdout"]["correct"] for k in b if k[0]==cond); worse=sum(c[k]["holdout"]["correct"]<b[k]["holdout"]["correct"] for k in b if k[0]==cond)
    print(cond,"POOLED holdout baseline C/W/A",bc,bw,ba,"candidate",cc,cw,ca,"| seeds cand better/worse correct:",better,worse)
