import httpx
import os
import unittest
from unittest.mock import patch, Mock
from cover_outcome import response


class ManagedReads(unittest.TestCase):
    def test_only_reconnect_for_managed_read(self):
        c=Mock()
        c.request.side_effect=[httpx.ConnectTimeout("ssl"),httpx.Response(200,json={"ok":True})]
        with patch.dict(os.environ,FANREN_CYCLE_INNER="1"):
            self.assertEqual(response(c,"GET","/v2/projects/sample/decision-outcomes",params={"limit":50}),{"ok":True})
        self.assertEqual(c.request.call_args_list[0],c.request.call_args_list[1])
        self.assertEqual(c.request.call_count,2)

    def test_no_write_or_unrelated_retries(self):
        for flag,verb,expected in [("1","POST",1),("0","GET",1),("1","GET",2)]:
            client=Mock()
            client.request.side_effect=httpx.ReadTimeout("unknown")
            with patch.dict(os.environ,FANREN_CYCLE_INNER=flag), self.assertRaises(httpx.ReadTimeout):
                response(client,verb,"/v2/projects/sample/registrations/test/outcome")
            self.assertEqual(client.request.call_count,expected)

    def test_rejections_are_final(self):
        client=Mock()
        client.request.return_value=httpx.Response(403)
        with patch.dict(os.environ,FANREN_CYCLE_INNER="1"), self.assertRaisesRegex(ValueError,"403"):
            response(client,"GET","/v2/projects/sample/registrations/test/outcome")
        self.assertEqual(client.request.call_count,1)

    def test_only_fixed_public_service_uses_daemon_route(self):
        from cover_outcome import project_client
        public = "https://mcp.aojiang.online/decision-service"
        proxy = "http://127.0.0.1:7897"
        for url, value, expected in [(public,proxy,proxy),(public,"http://other:7897",None),
                                     ("https://10.207.56.1/decision-service",proxy,None),
                                     ("https://mcp.aojiang.online.example/decision-service",proxy,None)]:
            with patch.dict(os.environ,DECISION_PROJECT_SERVICE_URL=url,DECISION_PROJECT_TOKEN="fixture",
                            HTTPS_PROXY=value),patch("httpx.Client") as client:
                project_client()
                self.assertEqual(client.call_args.kwargs.get("proxy"),expected)
                self.assertFalse(client.call_args.kwargs["trust_env"])
                self.assertFalse(client.call_args.kwargs["follow_redirects"])
