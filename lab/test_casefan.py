"""Pure simulations. No real device access, signals or shutdown."""
from pathlib import Path
import ast,sys,types,tempfile
from unittest.mock import patch
if sys.platform=='win32':
    sys.modules['fcntl']=types.ModuleType('fcntl')
src=Path(__file__).with_name('z423-casefan').read_text(encoding='utf-8')
scope={'__name__':'simulated'}
exec(compile(src,'casefan','exec'),scope)
G=scope['Guard']
cool=dict(k10temp=31,nvme=39,drivetemp=16)
normal={'cpu':(60,2304),'case':(60,991)}
def tick(g,n=1,read=normal,t=cool):
    return [g.step(read,t) for _ in range(n)][-1]
g=G()
assert tick(g,2)[0]==dict(case=70,cpu=70)
assert tick(g,3)[0]==dict(case=60,cpu=50)
assert tick(g,t=dict(cool,k10temp=46))[0]==dict(case=60,cpu=70)
assert tick(g,5,t=dict(cool,k10temp=43))[0]['cpu']==70
assert tick(g,3,t=dict(cool,k10temp=40))[0]['cpu']==60
assert tick(g,t=dict(cool,drivetemp=44))[0]==dict(case=90,cpu=60)
assert tick(g,3,t=dict(k10temp=32,nvme=55))[0]==dict(case=80,cpu=50)
assert tick(g,t=dict(k10temp=65))[0]['cpu']==90
assert tick(g,6,t=dict(k10temp=32))[0]==dict(case=60,cpu=50)
for t,v in [(23,50),(39.9,50),(40,60),(44.9,60),(45,70),(55,80),(65,90),(75,100)]:
    assert scope['demand']('cpu',{'k10temp':t})==v
assert scope['demand']('cpu',{})==60
assert tick(g,t=dict(k10temp=40))[0]['cpu']==60
assert tick(g,5,t=dict(k10temp=36))[0]['cpu']==60
assert tick(g,3,t=dict(k10temp=35))[0]['cpu']==50
print('CPU 50% only, rise at 40, return below 36 OK')
print("startup, independent curves, diskless, hysteresis OK")
for k,stopped in [('cpu',0),('case',223),('cpu',799),('case',65535)]:
    g=G()
    rd={**normal,k:(60,stopped)}
    assert tick(g,2,rd)[0][k]==70
    assert tick(g,1,rd)==({'case':100,'cpu':100},'')
    assert tick(g,3,rd)[1]==''
    assert tick(g,1,rd)[1]==k+' fan stall'
    assert tick(g,11)[0][k]==100
    assert tick(g,3)[0][k]==(50 if k=='cpu' else 60)
    g=G()
    tick(g,2,rd)
    assert tick(g,5)==({'case':60,'cpu':50},'')
print("stalls, transients and recovery OK")
for k,(hi,crit) in scope['LIMIT'].items():
    g=G()
    assert tick(g,5,t={**cool,k:hi})==({'case':100,'cpu':100},'')
    assert tick(g,3,t={**cool,k:crit})[1]==''
    assert tick(g,t={**cool,k:crit})[1]=='critical temperature'
print("all temperature limits OK")
for rd,temps in [(normal,{}),({**normal,'cpu':(None,None)},cool),({**normal,'case':(255,1200)},cool)]:
    g=G()
    assert tick(g,12,rd,temps)==({'case':100,'cpu':100},'')
    assert tick(g,1,rd,temps)[1]=='loss of monitoring'
print("missing sensors OK")
with patch.dict(scope,command=lambda *a: (_ for _ in ()).throw(OSError('fault'))):
    g=G()
    for i in range(12):
        goals,why=g.step(normal,cool)
        g.apply(normal,goals,i*5,[])
        if why: break
    assert why=='repeated fan control failure'
print("write failure escalation OK")
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    io=root/'io'
    io.write_bytes(bytes(256))
    en=root/'enable'
    en.write_text('N')
    scope.update(IO=io,ENABLE=en,MARK=root/'writer')
    if sys.platform=='win32':
        scope['signal']=types.SimpleNamespace(SIG_BLOCK=0,SIG_SETMASK=1,SIGTERM=2,SIGHUP=3,SIGINT=4)
    calls=[]
    def fake(fd,b,addr):
        assert en.read_text().strip()=='Y' and addr in (92,105)
        calls.append((addr,b[0]))
        return 1
    def readfake(fd,n,addr):
        assert addr==calls[-1][0] and n==1
        return bytes([calls[-1][1]])
    with patch.object(scope['signal'],'pthread_sigmask',create=True),patch.object(scope['os'],'pwrite',create=True,side_effect=fake),patch.object(scope['os'],'pread',create=True,side_effect=readfake):
        for k,addr in [('case',92),('cpu',105)]:
            for duty in scope['STEPS']:
                scope['command'](k,duty)
                assert en.read_text().strip()=='N' and calls[-1]==(addr,duty)
            try: scope['command'](k,0)
            except RuntimeError: pass
            else: raise AssertionError('accepted off')
        scope['command']('cpu',50)
        assert calls[-1]==(105,50)
        try: scope['command']('case',50)
        except RuntimeError: pass
        else: raise AssertionError('case speed too low')
        assert len(calls)==11
    with patch.object(scope['signal'],'pthread_sigmask',create=True),patch.object(scope['os'],'pwrite',create=True,side_effect=OSError('fault')):
        try: scope['command']('cpu',60)
        except OSError: pass
        else: raise AssertionError('missing exception')
    assert en.read_text().strip()=='N' and not scope['MARK'].exists()
    print('writes limited to two addresses, zero rejected, write switch closed OK')

# Only regular temporary files stand in for the EC.
if sys.platform in ('linux','win32'):
    import os
    if sys.platform=='win32':
        scope['signal'].pthread_sigmask=lambda *args: set()
    def simulate(mode=3,allowed=True,stall=False,recovery=False,badwrite=False):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            io=root/'io'
            en=root/'enable'
            en.write_text('N')
            raw=bytearray(256)
            raw[88:90]=bytes([240,mode])
            raw[107:109]=(1280 if stall or recovery else 2816).to_bytes(2,'big')
            raw[94:96]=(478 if stall or recovery else 990).to_bytes(2,'big')
            io.write_bytes(raw)
            writes=[]
            reads=[]
            orig=os.pwrite
            rd=os.pread
            def store(fd,b,off):
                assert en.read_text().strip()=='Y'
                assert off in [0x59,0x5c,0x69]
                writes.append((off,b[0]))
                if off==89 and badwrite:raise OSError('mode failed')
                if recovery and b[0]==100:
                    orig(fd,(3000).to_bytes(2,'big'),107)
                    orig(fd,(1500).to_bytes(2,'big'),94)
                return orig(fd,b,off)
            def fetch(fd,n,off):
                reads.append(off)
                return rd(fd,n,off)
            with patch.dict(scope,IO=io,ENABLE=en,RUN=root,MARK=root/'writer',
                            temperatures=lambda:cool,boot_allowed=lambda:allowed), \
                 patch.object(os,'pwrite',side_effect=store),patch.object(os,'pread',side_effect=fetch), \
                 patch.object(scope['time'],'sleep'):
                desc,err=scope['prepare_fans']()
                assert bool(err)==(not allowed or stall or badwrite or mode not in [3,11])
                assert (root/'mode-ok').exists()==(not err)
                assert en.read_text().strip()=='N' and not (root/'writer').exists()
                if mode==3 and allowed:
                    assert writes[:3]==[(89,11),(105,70),(92,70)]
                if recovery or err:assert writes[-2:]==[(105,100),(92,100)]
                again,err2=scope['prepare_fans']()
                assert bool(err2)==bool(err)
                assert reads.count(89)==int(allowed)
                assert writes.count((89,11))==int(allowed and mode==3)
                assert io.read_bytes()[88]==240 and en.read_text().strip()=='N'
            print('PASS',mode,allowed,stall,recovery,badwrite,desc,again)
    simulate()
    simulate(11)
    simulate(0)
    simulate(allowed=False)
    simulate(stall=True)
    simulate(recovery=True)
    simulate(badwrite=True)
    print('All startup simulations passed')
