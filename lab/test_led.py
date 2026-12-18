"""Run in isolation. All LED reads and writes use mock data."""
import types,sys,tempfile
from pathlib import Path
from unittest.mock import patch
if sys.platform=='win32':sys.modules['fcntl']=types.ModuleType('fcntl')
s={'__name__':'sim'}
exec(compile(Path(__file__).with_name('z423-bayled').read_bytes(),'bayled','exec'),s)
i=s['Indication']()
def lamp(n,d):
    x=i.targets(n,d)
    return [x[a] for a in range(81,85)]
d={4:('sda','4',20,0)}
assert lamp(0,{})==[0]*4
assert lamp(1,d)==[1,0,0,0]
assert lamp(2,d)==[1,0,0,0]
b={4:('sda','4',21,0)}
assert lamp(3,b)==[4,0,0,0]
assert lamp(5,b)==[4,0,0,0]
assert lamp(6,b)==[1,0,0,0]
assert lamp(7,{4:('sda','4',21,1)})==[4,0,0,0]
assert lamp(8,{})==[0]*4
assert lamp(9,{4:('sdc','7',93,0)})==[1,0,0,0]
four={j:('sd'+chr(96+j),str(15+j),24,0) for j in range(1,5)}
assert lamp(10,four)==[1]*4
four[3]=('sdc','18',25,0)
assert lamp(11,four)==[1,4,1,1]
assert lamp(12,{4:('sdd','19',25,0)})==[4,0,0,0]
print('empty, idle, activity, hold, replacement, simulated four bays OK')
with tempfile.TemporaryDirectory() as td:
    p=Path(td)
    if sys.platform!='win32':
        root=p/'block';root.mkdir()
        pci=p/'pci';pci.mkdir()
        for name,a,bus,port in [('sdc','ata9',pci,4),('sdb','ata4',p/'usb',4),('sda','ata5',pci,5)]:
            portd=bus/a/'ata_port'/a
            portd.mkdir(parents=True)
            (portd/'port_no').write_text(str(port))
            disk=bus/a/'host3'/'block'/name
            disk.mkdir(parents=True)
            (disk/'diskseq').write_text('42')
            (disk/'stat').write_text('1 0 0 0 2 0 0 0 0 0 0')
            (root/name).symlink_to(disk)
        assert s['drives'](root,pci)=={4:('sdc','42',3,0)}
        print('PCI isolation, port renumbering, USB/port 5 exclusion OK')
    en=p/'en';en.write_text('N')
    io=p/'io';io.write_bytes(bytes(256))
    s.update(IO=io,ENABLE=en,MARK=p/'writer',window=lambda:True)
    if sys.platform=='win32':s['signal']=types.SimpleNamespace(SIG_BLOCK=0,SIG_SETMASK=1,SIGTERM=2,SIGINT=3,SIGHUP=4)
    data=bytearray(256)
    def wr(fd,v,addr):
        assert 81<=addr<=84 and en.read_text().strip()=='Y' and v[0] in (0,1,4)
        data[addr]=v[0]
        return 1
    with patch.object(s['signal'],'pthread_sigmask',create=True),patch.object(s['os'],'pread',create=True,side_effect=lambda fd,n,a:bytes(data[a:a+n])),patch.object(s['os'],'pwrite',create=True,side_effect=wr):
        for v in (1,4,1,0):
            assert s['apply'](81,v) and data[81]==v and en.read_text().strip()=='N'
        for a,v in [(0x58,1),(0x5c,1),(0x69,1),(81,8)]:
            try:s['apply'](a,v)
            except RuntimeError:pass
            else:raise AssertionError('out of bounds')
        data[81]=8
        assert not s['apply'](81,1) and data[81]==8
        with patch.object(s['os'],'pwrite',side_effect=OSError('mock failure')):
            try:s['apply'](82,1)
            except OSError:pass
            else:raise AssertionError('no error')
        assert en.read_text().strip()=='N' and not s['MARK'].exists()
        s['window']=lambda:False
        assert not s['apply'](82,1) and data[82]==0
print('command scope, alarms, write failure cleanup and fan priority OK')
