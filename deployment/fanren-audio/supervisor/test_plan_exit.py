from unittest import TestCase
import plan_close


class ExitTests(TestCase):
    def test_original_process_only(self):
        report=dict(request="a"*64,pid=47)
        raw=plan_close.canonical(report)
        receipt=" ".join(["run","2","window",report["request"],"1800000000","47","e"*64,
                          plan_close.digest(raw),"exited active=0 total=1 exit=0"])
        def check(value):
            plan_close.check_exit(report,raw,value,"run",2,"window")
        check(receipt)
        for old,new in [("exit=0",""),("exit=0","exit=7"),("47 ","48 "),("total=1","total=2"),
                        ("active=0","active=1"),("window","other"),("run","foreign"),
                        (" 2 "," 3 "),(plan_close.digest(raw),"f"*64)]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                check(receipt.replace(old,new))
