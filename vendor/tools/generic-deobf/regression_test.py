import json, os, subprocess, sys, glob, time
ROOT='/home/user/luauxom-site'
SAMPLES=os.path.join(ROOT,'public/samples')
DEOBF='/home/user/tools/generic-deobf/deobf.py'
def run_one(path):
    out='/tmp/luauxom-reg-'+os.path.basename(path)+'.out.lua'
    rep='/tmp/luauxom-reg-'+os.path.basename(path)+'.json'
    t0=time.time()
    r=subprocess.run(['python3',DEOBF,path,'-o',out,'--report',rep], capture_output=True, text=True, timeout=60)
    ms=int((time.time()-t0)*1000)
    report={}
    if os.path.exists(rep):
        try: report=json.load(open(rep))
        except: pass
    ok=os.path.exists(out) and os.path.getsize(out)>20
    return {'sample':os.path.basename(path),'ok':ok,'ms':ms,'confidence':report.get('confidence'),'passes':[p['name'] for p in report.get('passes',[])],'signatures':report.get('signatures',[])}

def main():
    files=sorted(glob.glob(os.path.join(SAMPLES,'*.lua'))+glob.glob(os.path.join(SAMPLES,'*.luau'))+glob.glob(os.path.join(SAMPLES,'*.txt')))
    # also try manifest
    manifest=os.path.join(SAMPLES,'manifest.json')
    if os.path.exists(manifest):
        try:
            m=json.load(open(manifest))
            for s in m.get('samples',[]):
                p=s.get('path') or s.get('file') or s.get('name')
                if not p: continue
                if not os.path.isabs(p): p=os.path.join(SAMPLES, os.path.basename(p))
                if os.path.exists(p) and p not in files: files.append(p)
        except: pass
    files=files[:30]
    results=[]
    for f in files:
        try: results.append(run_one(f))
        except Exception as e: results.append({'sample':os.path.basename(f),'ok':False,'error':str(e)})
    summary={'total':len(results),'ok':sum(1 for r in results if r.get('ok')),'results':results}
    print(json.dumps(summary, indent=2))
if __name__=='__main__': main()
