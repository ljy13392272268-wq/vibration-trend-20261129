import json, os, subprocess, sys
S="/home/hatch/workspace/makefun/vibration/scratch/synth-backup"
K="/home/hatch/workspace/makefun/kits-new/x/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit"
truths=json.load(open(f"{S}/truths.json"))
# run classifier
env=dict(os.environ, MAKEFUN_INPUT_DIR=f"{S}/in", MAKEFUN_OUTPUT_DIR=f"{S}/out")
subprocess.run([sys.executable, "/home/hatch/workspace/makefun/vibration/main.py"], env=env, check=True)
by_label={}
fails=[]
for cid, ref in sorted(truths.items()):
    got=json.load(open(f"{S}/out/{cid}.out"))
    ok = got["label"]==ref["label"]
    onset_ok = True
    if ref["label"] in ("sustained_rise","step_stable","spike_recovery"):
        if got["onset_time"] is None: onset_ok=False
        else:
            # checker: use the kit checker for exactness
            r=subprocess.run(["node", f"{K}/examples/reference/checker/main.ts",
                f"{S}/in/{cid}.in", f"{S}/ref/{cid}.out", f"{S}/out/{cid}.out"],
                capture_output=True, text=True)
            onset_ok = (r.returncode==0)
            ok = ok and onset_ok
    else:
        onset_ok = got["onset_time"] is None
        ok = ok and onset_ok
    by_label.setdefault(ref["label"], [0,0])
    by_label[ref["label"]][1]+=1
    if ok: by_label[ref["label"]][0]+=1
    else:
        fails.append((cid, ref, got))
print("per-label pass (label+onset):")
for lab,(p,tot) in sorted(by_label.items()):
    print(f"  {lab:17s} {p}/{tot}")
print(f"TOTAL {sum(p for p,_ in by_label.values())}/{sum(t for _,t in by_label.values())}")
for cid, ref, got in fails:
    print(f"FAIL {cid}: want {ref} got {got}")
