from unittest import TestCase
import first_connection as c


class CrossHost(TestCase):
    def test_only_the_same_read_in_the_same_exchange(self):
        request=dict(scope={"issue_id":c.w.FIRST_ISSUE},release=c.release(),nonce="c"*64)
        result=dict(total=12,visible=9,progress=3,owners=2,visible_sha256="f"*64,
                    unreturned=1,target_unreturned=1,execution_permitted=False)
        exact=dict(request,**result)
        c.verify(request,exact,result,1)
        for field in exact:
            with self.subTest(field=field),self.assertRaises(ValueError):
                c.verify(request,dict(exact,**{field:None}),result,1)
        for elapsed in (-1,21):
            with self.assertRaises(ValueError):
                c.verify(request,exact,result,elapsed)
        with self.assertRaises(ValueError):
            c.verify(request,dict(exact,extra=True),result,1)
