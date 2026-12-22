"""No business Job, GPU, service, credentials or accounting."""
import ctypes as c
from ctypes import wintypes as w
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

if __package__:
    from . import job_observer as j
else:
    import job_observer as j


class ObserverTests(unittest.TestCase):
    def test_fail_closed(self):
        with patch.object(j, "_Kernel") as kernel:
            read = kernel.return_value.sample
            read.return_value = (42,None,1,1)
            body = dict(pid=42,actual_exit_code=0,own_job_active_processes_after=0)
            observer = j.JobObserver({"run":1},1,2,42,
                    lambda key:dict(run=json.dumps({"job":body})))
            for sample in [(41,0,0),(42,None,0),(42,0,1),(42,1,0)]:
                read.return_value = (*sample,2)
                with self.assertRaises(ValueError):
                    observer.terminal()
            read.return_value = (42,0,0,2)
            self.assertTrue(observer({"run":1},"start")["supervisor_final"])
            body["pid"]=41
            for key,branch in [({"run":1},"start"),({"run":1},"sealed"),({"run":2},"start")]:
                with self.assertRaises(ValueError):
                    observer(key,branch)
            read.side_effect = OSError("lost handle")
            with self.assertRaises(OSError):
                observer.terminal()

    @unittest.skipUnless(sys.platform=="win32","native Win only")
    def test_windows(self):
        import _winapi
        api = c.WinDLL("kernel32",use_last_error=True)
        api.CreateJobObjectW.argtypes = [w.LPVOID,w.LPCWSTR]
        api.CreateJobObjectW.restype = w.HANDLE
        api.AssignProcessToJobObject.argtypes = [w.HANDLE,w.HANDLE]
        api.ResumeThread.argtypes = [w.HANDLE]
        job = api.CreateJobObjectW(None,None)
        self.assertTrue(job)
        self.addCleanup(_winapi.CloseHandle,job)
        command = subprocess.list2cmdline([sys.executable,"-IBS","-c","pass"])
        process,thread,pid,_ = _winapi.CreateProcess(
            sys.executable,command,None,None,False,0x4,None,None,subprocess.STARTUPINFO())
        try:
            if not api.AssignProcessToJobObject(job,process):
                raise c.WinError(c.get_last_error())
            observer = j.JobObserver({},job,process,pid,None)
            with self.assertRaises(ValueError):
                observer.terminal()
            self.assertEqual(api.ResumeThread(thread),1)
            self.assertEqual(_winapi.WaitForSingleObject(process,10000),0)
            self.assertEqual(observer.terminal()["pid"],pid)
        finally:
            if _winapi.WaitForSingleObject(process,0)==258:
                _winapi.TerminateProcess(process,1)
                _winapi.WaitForSingleObject(process,3000)
            _winapi.CloseHandle(thread)
            _winapi.CloseHandle(process)


if __name__=="__main__":
    unittest.main()
