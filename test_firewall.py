import sys
import unittest
from unittest.mock import patch

import windows_firewall as fw


class FirewallTests(unittest.TestCase):
    ip = "192.168.1.3"
    port = 52822

    def setUp(self):
        self.data = dict(profile="Private", alias="WLAN", index=17, medium="Wireless", prefix=24,
                         defaultAllow=False, disabled=False, denyInbound=False, denyLocal=False, rules=[])
        self.allow = dict(action="Allow", profiles="Private", aliases=["WLAN"], types="Wireless",
                          local=["Any"], remote=["LocalSubnet"], protocol="TCP", ports=["Any"],
                          sourcePorts=["Any"], service="Any")

    def state(self, **changes):
        return fw.classify({**self.data, **changes}, self.ip, self.port).state

    def test_public_rule_does_not_cover_private_wlan(self):
        for wrong in (dict(profiles="Public"),dict(types="Wired"),dict(aliases=["Ethernet"]),
                      dict(protocol="UDP"),dict(ports=["443"]),dict(service="Other")):
            self.assertEqual("missing", self.state(rules=[{**self.allow, **wrong}]))
        self.assertEqual("missing",self.state())
        self.assertEqual("allowed",self.state(rules=[self.allow]))
        self.assertEqual("allowed",self.state(medium="Wired",rules=[dict(self.allow,types="Any",
            profiles="Private, Public", aliases=["Any"], ports=["52000-53000"], remote=["192.168.1.0/24"])]))

    def test_no_inappropriate_elevation(self):
        self.assertEqual("allowed",self.state(defaultAllow=True))
        self.assertEqual("blocked",self.state(rules=[self.allow,dict(self.allow,action="Block")]))
        self.assertEqual("policy",self.state(denyInbound=True,rules=[self.allow]))
        self.assertEqual("policy",self.state(denyLocal=True))
        self.assertEqual("public",self.state(profile="Public"))
        self.assertEqual("policy",self.state(profile="Domain"))
        self.assertEqual("disabled",self.state(disabled=True))
        self.assertEqual("custom",self.state(rules=[dict(self.allow,remote=["192.168.1.9"])]))

    @patch.object(sys,"frozen",True,create=True)
    @patch("windows_firewall._request")
    @patch("windows_firewall.inspect")
    def test_consent_and_verification(self, inspect, elevate):
        missing = fw.Check("missing","WLAN",17)
        allowed = fw.Check("allowed","WLAN",17)
        inspect.return_value = missing
        self.assertEqual(missing,fw.check(self.ip,self.port))
        self.assertEqual(missing,fw.check(self.ip,self.port,fw.Check("missing","LAN",5)))
        inspect.return_value = allowed
        self.assertEqual(allowed,fw.check(self.ip,self.port,missing))
        elevate.assert_not_called()
        inspect.return_value = missing
        elevate.return_value = "cancelled"
        self.assertEqual("cancelled",fw.check(self.ip,self.port,missing).state)
        elevate.assert_called_once_with(self.ip,missing)
        elevate.return_value = "ok"
        self.assertEqual("failed",fw.check(self.ip,self.port,missing).state)
        inspect.side_effect = [missing,allowed]
        self.assertEqual(allowed,fw.check(self.ip,self.port,missing))

    @patch("windows_firewall._request")
    def test_check_failure_is_not_permission(self, elevate):
        with patch("windows_firewall.inspect",side_effect=ValueError):
            self.assertEqual("unknown",fw.check(self.ip,self.port).state)
        elevate.assert_not_called()
        path = "C:\\用户's folder\\$(Write-Host hi)\\LightLink.exe"
        with patch.object(sys,"executable",path):
            self.assertNotIn("Write-Host",fw._context(self.ip))


if __name__=="__main__":
    unittest.main()
