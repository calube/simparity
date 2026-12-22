"""Run from the repo root after 'source activate.sh' in Bash. Only edits temporary copies."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile

target = r'Text("\(start, style: .timer) ago")'
variants = {
    "interpolated": target,
    "interpolated-only": r'Text("\(start, style: .timer)")',
    "direct": 'Text(start, style: .timer)',
    "direct-and-interpolated": target,
}
app = Path("Countertop").resolve()
dest = Path("runs/timers").resolve()
dest.mkdir(parents=True, exist_ok=False)

def run(item):
    name, text = item
    out = dest / name
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        job = Path(temp) / "Countertop"
        shutil.copytree(app, job, ignore=shutil.ignore_patterns("build","xcuserdata","DerivedData"))
        source = job / "Countertop/SwiftUIProbes.swift"
        content = source.read_text()
        if content.count(target) != 1:
            raise ValueError("Timer source differs from probe")
        source.write_text(content.replace(target, text))
        if name == "direct-and-interpolated":
            # Render these as two neighboring views in a single parent.
            source.write_text(content.replace('VStack { elapsed }','VStack { elapsed; Text(start, style: .timer) }'))
        env = dict(os.environ, ISIM_DATA=str(Path(temp)/"data"))
        env.pop("ISIM_ANIMATIONS",None)
        env.pop("ISIM_SKIP_LAUNCH_SCREEN",None)
        subprocess.run(["isim","build","-project","Countertop.xcodeproj","-scheme","Countertop"],
                       cwd=job,env=env,check=True,timeout=120,stdout=subprocess.PIPE)
        script = "wait 1; dump views early.txt; shot early.png; wait 4; dump views late.txt; shot late.png; quit"
        with (out/"run.log").open("w") as log:
            subprocess.run(["isim","run",str(job/"build/Countertop.app"),"--device","iphone15","--os","18",
                            "--headless","--script",script,"-timer-probe","-in-stack"],
                           cwd=out,env=env,check=True,timeout=30,stdout=log,stderr=subprocess.STDOUT)
        samples=[re.findall(r" text=(.*)",(out/(part+".txt")).read_text()) for part in ("early","late")]
        return name, samples

with ThreadPoolExecutor(max_workers=4) as pool:
    for name, samples in pool.map(run,variants.items()):
        print(name, samples)
