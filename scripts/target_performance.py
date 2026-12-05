"""Measure actual WSL host RAM via Windows CIM while running a real local-model episode."""
import argparse,json,subprocess,threading,time,sys,tempfile,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agentforge.engine import run_episode

def main():
    p=argparse.ArgumentParser();p.add_argument('--provider',required=True);p.add_argument('--model',required=True);p.add_argument('--output',required=True);a=p.parse_args();samples=[];errors=[];stop=threading.Event()
    def sample():
        while not stop.is_set():
            try:
                out=subprocess.check_output(['powershell.exe','-NoProfile','-NonInteractive','-Command','$o=Get-CimInstance Win32_OperatingSystem; [int64](($o.TotalVisibleMemorySize-$o.FreePhysicalMemory)*1024)'],timeout=10,text=True)
                samples.append(int(out.strip()))
            except Exception as e:errors.append(str(e));break
            stop.wait(1)
    if not a.model or not a.provider or not shutil.which('powershell.exe'):
        Path(a.output).write_text(json.dumps({'passed':False,'reason':'WSL Windows CIM and installed model required'}));return 1
    t=threading.Thread(target=sample,daemon=True);t.start()
    try:
        with tempfile.TemporaryDirectory() as d:r=run_episode('configuration-drift-recovery','local',42,'docker',d,a.model,steps=40,provider=a.provider,profile='balanced')
    except Exception as e:r={'status':'BLOCKED','error':str(e)}
    finally:stop.set();t.join(12)
    peak=max(samples,default=0);passed=len(samples)>=2 and not errors and peak<14*1024**3 and r.get('status')=='COMPLETED'
    Path(a.output).write_text(json.dumps({'passed':passed,'host_used_ram_peak_bytes':peak,'samples':len(samples),'sampling_errors':errors,'episode':r,'note':'RAM sampled at approximately one-second intervals; latency targets not guaranteed.'},indent=2));return 0 if passed else 1
if __name__=='__main__':raise SystemExit(main())
