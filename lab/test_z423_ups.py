"""Offline tests: subprocess execution is replaced before any monitor loop runs."""
import importlib.machinery
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, main, mock
import tempfile
import os
import json
import subprocess

loader = importlib.machinery.SourceFileLoader('z423_ups', str(Path(__file__).with_name('z423-ups')))
ups=importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name,loader))
loader.exec_module(ups)
def battery(**kw):
    return dict(dict(ac=0,present=1,status='Discharging',level='Normal',percent=88,
                     energy_uwh=24400000,full_uwh=27705000),**kw)
def ac():
    return battery(ac=1,status='Not charging',percent=100)
class EndTrace(Exception):
    pass

def trace(frames,armed=True,results=None, rereads=None, last_reads=None):
    # No host calls, no real sleeps, and no systemd access.
    idx=0
    calls=[]
    states=[]
    reads=0
    def sample():
        nonlocal reads
        reads+=1
        if last_reads and idx in last_reads and reads>=3:
            return last_reads[idx]
        if rereads and idx in rereads and reads>=2:
            return rereads[idx]
        return frames[idx]
    def advance(_):
        nonlocal idx,reads
        idx+=1
        reads=0
        if idx==len(frames):
            raise EndTrace
    def runner(command,**kw):
        assert tuple(command)==('/usr/bin/systemctl','--no-block','--no-ask-password','poweroff')
        calls.append(2*idx)
        return SimpleNamespace(returncode=0 if not results else results.pop(0))
    with mock.patch.object(ups,'subprocess', SimpleNamespace(run=runner,DEVNULL=-3,TimeoutExpired=subprocess.TimeoutExpired)), \
         mock.patch.object(ups,'time',SimpleNamespace(monotonic=lambda:2*idx,sleep=advance)), \
         mock.patch.object(ups,'sample',side_effect=sample), \
         mock.patch.object(ups,'make_logger'), mock.patch.object(ups,'notify'), \
         mock.patch.object(ups,'write_status',side_effect=states.append):
        try:
            ups.monitor(armed,ups.Policy())
        except EndTrace:
            pass
    return calls, states

class UPS(TestCase):
    def test_mains_long(self):
        self.assertEqual(trace([ac()]*500)[0],[])
    def test_normal_shutdown_once(self):
        calls,states=trace([battery()]*85)
        self.assertEqual(calls,[60])
        self.assertEqual(states[29]['remaining_s'],2)
    def test_dry_run(self):
        self.assertEqual(trace([battery()]*60,armed=False)[0],[])
    def test_low_battery(self):
        self.assertEqual(trace([battery(percent=25)]*40)[0],[10])
        self.assertEqual(trace([battery(percent=26)]*40)[0],[60])
    def test_critical_level_without_percent(self):
        self.assertEqual(trace([battery(percent=None,level='Critical')]*30)[0],[10])
    def test_ac_restored(self):
        self.assertEqual(trace([battery()]*30+[ac()]*100)[0],[])
    def test_last_second_ac_restore(self):
        self.assertEqual(trace([battery()]*31+[ac()]*2,rereads={30:ac()})[0],[])
    def test_recovery_while_logging(self):
        self.assertEqual(trace([battery()]*31+[ac()]*3,last_reads={30:ac()})[0],[])
        self.assertEqual(trace([battery(percent=10)]*6+[ac()]*8,last_reads={5:ac()})[0],[])
    def test_low_clears_before_request(self):
        self.assertEqual(trace([battery(percent=23)]*6+[battery()]*35,last_reads={5:battery()})[0],[60])
    def test_unknown_mains_battery(self):
        self.assertEqual(ups.condition(battery(ac=1, status=None)), 'status-unknown')
        self.assertEqual(trace([battery(ac=1,status='Unknown')]*41)[0],[])
    def test_unknown_sample_resets_clock(self):
        for frame in (battery(ac=None),battery(present=None),battery(present=0),battery(status=None),battery(status='Unknown')):
            self.assertEqual(trace([battery()]*27+[frame]+[battery()]*35)[0],[116])
    def test_lost_battery_and_conflict(self):
        for frame in (battery(ac=1),battery(present=0),battery(status='Charging'),battery(status='Not charging')):
            self.assertEqual(trace([frame]*40)[0],[])
    def test_repeated_outages(self):
        self.assertEqual(trace(([battery()]*20+[ac()])*3+[battery()]*35)[0],[186])
    def test_low_while_outage(self):
        self.assertEqual(trace([battery()]*10+[battery(percent=20)]*30)[0],[30])
    def test_bad_percent_not_required(self):
        self.assertEqual(trace([battery(percent=None)]*36)[0],[60])
    def test_transient_low(self):
        self.assertEqual(trace([battery(percent=1)]*3+[battery()]*40)[0],[60])
    def test_shutdown_failure_retries(self):
        self.assertEqual(trace([battery()]*42,results=[1,0])[0],[60,70])
        self.assertEqual(trace([battery()]*33+[ac()]*10,results=[1])[0],[60])
    def test_sample_gap(self):
        p=ups.Policy()
        for t in range(0,56,2):
            p.step(battery(),t)
        self.assertEqual(p.step(battery(),150)[1],60)
        self.assertEqual(p.step(battery(),100)[1],60)
    def test_limits(self):
        for params in [(0,20,0),(60,0,10),(60,25,65),(601,25,10)]:
            with self.assertRaises(ValueError):
                ups.Policy(*params)
    def test_sensor_parsing(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            a=d/'ADP1'; b=d/'BAT0'; a.mkdir(); b.mkdir()
            with mock.patch.object(ups,'AC',a),mock.patch.object(ups,'BAT',b):
                self.assertEqual(ups.condition(ups.sample()),'ac-unknown')
                for f,val in [(a/'online','0'),(a/'type','Mains'),(b/'present','1'),(b/'type','Battery'),
                              (b/'status','Discharging'),(b/'energy_now','1000'),(b/'energy_full','5000')]:
                    f.write_text(val+'\n')
                self.assertEqual(ups.condition(ups.sample()),'on-battery')
                self.assertEqual(ups.sample()['percent'],20)
                (b/'capacity').write_text('101')
                (b/'energy_full').write_text('0')
                self.assertIsNone(ups.sample()['percent'])
                (a/'online').write_text('invalid')
                self.assertIsNone(ups.sample()['ac'])
    def test_failed_executable(self):
        self.assertEqual(ups.dispatch(True, mock.Mock(side_effect=OSError())), 'failed')
    def test_no_command_without_service(self):
        with mock.patch.dict(os.environ,{},clear=True),mock.patch.object(ups.sys,'argv',['z423-ups','--run']),mock.patch.object(ups.os,'geteuid',return_value=0,create=True):
            with self.assertRaises(SystemExit):
                ups.main()
if __name__=='__main__':
    main(verbosity=2)
