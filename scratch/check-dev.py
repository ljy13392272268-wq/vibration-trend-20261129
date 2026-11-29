"""Check the 8 public dev examples with the kit checker. Run: python3 check-dev.py"""
import json, os, subprocess, sys

ROOT = "/home/hatch/workspace/makefun/vibration"
K = "/home/hatch/workspace/makefun/kits-new/x/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit/u-quick-pika-95-7579-vibration-trend-classification-8b5c2a08-kit"

env = dict(os.environ, MAKEFUN_INPUT_DIR=f"{ROOT}/scratch/in",
           MAKEFUN_OUTPUT_DIR=f"{ROOT}/scratch/out")
os.makedirs(f"{ROOT}/scratch/out", exist_ok=True)
subprocess.run([sys.executable, f"{ROOT}/main.py"], env=env, check=True)
ok = 0
for i in range(1, 9):
    r = subprocess.run(
        ["node", f"{K}/examples/reference/checker/main.ts",
         f"{ROOT}/scratch/in/dev-{i}.in",
         f"{K}/examples/reference/dev-{i}.out",
         f"{ROOT}/scratch/out/dev-{i}.out"],
        capture_output=True, text=True)
    got = json.load(open(f"{ROOT}/scratch/out/dev-{i}.out"))
    ref = json.load(open(f"{K}/examples/reference/dev-{i}.out"))
    good = r.returncode == 0
    ok += good
    print(f"dev-{i}: {'PASS' if good else 'FAIL'} want {ref} got {got}"
          + ("" if good else " | " + (r.stdout + r.stderr).strip().split("\n")[-1]))
print(f"dev {ok}/8")
