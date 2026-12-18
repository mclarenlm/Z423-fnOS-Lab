"""Isolated simulation. All writable paths are files in a temporary directory."""
import importlib.machinery as machinery, importlib.util as util
import tempfile, unittest, os
from pathlib import Path
from unittest.mock import patch
loader=machinery.SourceFileLoader('power',str(Path(__file__).with_name('z423-sata-power')))
m=util.module_from_spec(util.spec_from_loader(loader.name,loader))
loader.exec_module(m)
if os.name=='nt':
    from types import SimpleNamespace
    m.signal=SimpleNamespace(SIG_BLOCK=0,SIG_SETMASK=1,SIGTERM=2,SIGHUP=3,SIGINT=4,
                             pthread_sigmask=lambda *args: set())
class TestPower(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        m.STATE=root
        m.EC=root/'ec'
        m.EN=root/'enable'
        m.EC.write_bytes(b'\x00'*88+b'\xf0\x03')
        m.EN.write_text('N')
        m.SYS=root
        (root/'block').mkdir()
        for name in ('hardware','services'):
            self.enterContext(patch.object(m,name))
        self.speed=self.enterContext(patch.object(m,'links',return_value=['<unknown>']*5))
        self.enterContext(patch.object(m.time,'sleep'))
        self.samples=self.enterContext(patch.object(m,'sample',side_effect=[10,10,15,15]))
        self.write=self.enterContext(patch.object(os,'pwrite',wraps=os.pwrite))
    def tearDown(self):
        self.assertEqual(m.text(m.EN),'N')
        self.assertEqual(m.EC.read_bytes()[89],3)
    def test_on(self):
        m.main(True)
        self.assertEqual(self.write.call_count,1)
        self.assertEqual(self.write.call_args.args[1:],(b'\xff',88))
        self.assertEqual(m.supply(),255)
        m.main(True)
        self.assertEqual(self.write.call_count,1)
    def test_readonly(self):
        m.main(False)
        self.write.assert_not_called()
    def test_online(self):
        (m.SYS/'block/sda').touch()
        with self.assertRaises(RuntimeError):m.main(True)
        self.write.assert_not_called()
    def test_link(self):
        self.speed.return_value=['3.0 Gbps']
        with self.assertRaises(RuntimeError):m.main(True)
        self.write.assert_not_called()
    def test_unexpected(self):
        m.EC.write_bytes(b'\x00'*88+b'\xf8\x03')
        with self.assertRaises(RuntimeError):m.main(True)
        self.write.assert_not_called()
    def test_changed(self):
        self.samples.side_effect=[10,15,None]
        with self.assertRaises(RuntimeError):m.main(True)
        self.write.assert_not_called()
    def test_error(self):
        self.write.side_effect=OSError('simulated write failure')
        with self.assertRaises(OSError):m.main(True)
        self.assertEqual(m.text(m.EN),'N')
        with self.assertRaises(RuntimeError):m.main(True)
        self.assertEqual(self.write.call_count,1)
    def test_interlock(self):
        a=dict(version='dual-1',time=99,case_rpm=478,cpu_rpm=1280,temps=dict(k10temp=25,nvme=35),
               error='',fault='',hot=0,low=0,blind=0,boost=0,case_write_errors=0,cpu_write_errors=0,
               cpu_target=70,cpu_pwm=70,case_target=70,case_pwm=70)
        u=dict(ac=1,present=1,monotonic_s=19,mode='armed',state='mains')
        d=dict(time=97,disks={},pending=False,lamps=[0]*4)
        self.assertTrue(m.healthy(a,u,d,100,20))
        for vals in (dict(time=90),dict(cpu_rpm=0),dict(case_rpm=223),dict(fault='hot'),
                     dict(temps={}),dict(temps={'k10temp':85,'nvme':40}),dict(cpu_target=50)):
            self.assertFalse(m.healthy(a|vals,u,d,100,20))
        for vals in (dict(state='battery'),dict(ac=0),dict(present=0),dict(monotonic_s=1)):
            self.assertFalse(m.healthy(a,u|vals,d,100,20))
        self.assertFalse(m.healthy(a,u,d|dict(disks={'4':'sda'}),100,20))
if __name__=='__main__':
    unittest.main(verbosity=2)
