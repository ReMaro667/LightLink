"""Offline regression tests for the Windows pairing and relay boundary."""
import ipaddress
import json
import os
from pathlib import Path
import ssl
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest.mock import Mock, patch

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from bridge import Projects, SecureHost, Problem
from pairing import Pairing
from relay_client import Session, configuration, pinned_context
from relay_transfer import export_preset, import_preset


class PresetTransfer(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file=Path(tmp.name)/"轻连.llrelay"
        self.password="测试用迁移口令-abcdef"
        self.preset={"origin":"https://test.example.org","secret":"K"*48}

    def test_round_trip_only_setup(self):
        export_preset(self.file,dict(self.preset,token="excluded",projects=["private"]),self.password)
        raw=self.file.read_bytes()
        for value in (*self.preset.values(), self.password):
            self.assertNotIn(value.encode(),raw)
        self.assertEqual(import_preset(self.file,self.password),self.preset)
        export_preset(self.file,self.preset,self.password)
        self.assertNotEqual(raw,self.file.read_bytes())

    def test_invalid_transfer(self):
        export_preset(self.file,self.preset,self.password)
        with self.assertRaises(ValueError):
            import_preset(self.file,"incorrect-password")
        for raw in (self.file.read_bytes()[:-20],os.urandom(6000),b""):
            self.file.write_bytes(raw)
            with self.assertRaises(ValueError):
                import_preset(self.file,self.password)

    def test_prevent_overwrite(self):
        self.file.write_bytes(b"keep")
        for preset,password in ((self.preset,"short"),(dict(self.preset,origin="http://invalid"),self.password)):
            with self.assertRaises(ValueError):
                export_preset(self.file,preset,password)
        self.assertEqual(self.file.read_bytes(),b"keep")
        with self.assertRaises(ValueError):
            export_preset(self.file.with_suffix(".bin"),self.preset,self.password)


class PhoneKey(unittest.TestCase):
    def setUp(self):
        self.store=Mock()
        self.store.load.return_value=None
        self.host=SecureHost(ipaddress.ip_address("127.0.0.1"),0,Projects(),store=self.store,defer_listen=True)
        self.addCleanup(self.host.projects.close)
        self.addCleanup(self.host.server_close)
        self.setup={"origin":"https://test.example.org","secret":"K"*43}
        start=patch("relay_client.Relay.start")
        start.start()
        self.addCleanup(start.stop)

    def test_expired_cancelled_and_replaced(self):
        host=self.host
        first=host.invite(self.setup)
        old=host.relay
        fresh=host.invite(self.setup)
        self.assertNotEqual(first.code,fresh.code)
        with self.assertRaises(Problem):
            host.claim(old,first)
        with self.assertRaises(Problem):
            host.claim(host.relay,first)
        fresh.expires=0
        with self.assertRaises(Problem):
            host.claim(host.relay,fresh)
        host.cancel_invite(fresh)
        self.assertIsNone(host.relay)
        self.assertIsNone(host.token)
        self.store.save.assert_not_called()

    def test_single_use_and_pairing_race(self):
        host=self.host
        key=host.invite(self.setup)
        relay=host.relay
        self.assertNotIn(self.setup["secret"],key.code)
        with self.assertRaises(Problem):
            host.dispatch("/pair","Bearer "+host.code,{},relay=relay)
        with self.assertRaises(Problem):
            host.dispatch("/status","Bearer "+key.code,{},relay=relay)
        self.store.save.side_effect=OSError()
        with self.assertRaises(Problem):
            host.claim(relay,key)
        self.assertIsNone(host.token)
        self.store.save.side_effect=None
        result=host.claim(relay,key)
        self.assertEqual(result["token"],host.token)
        self.assertNotIn(self.setup["secret"],json.dumps(result))
        self.assertNotEqual(key.keys["request"],result["remote"]["request"])
        with self.assertRaises(Problem):
            host.claim(relay,key)
        with self.assertRaises(Problem):
            host.dispatch("/pair","Bearer "+host.code,{})
        sync=host.invite(self.setup)
        self.assertTrue(sync.sync)
        self.assertNotIn(host.token,sync.code)
        self.assertNotIn("token",host.claim(relay,sync))
        self.assertEqual(host.token,result["token"])
        host.renew()
        key=host.invite(self.setup)
        relay=host.relay
        host.dispatch("/pair","Bearer "+host.code,{})
        with self.assertRaises(Problem):
            host.claim(relay,key)
        self.assertIsNone(host.relay)


class Frames(unittest.TestCase):
    def setUp(self):
        self.phone=configuration("https://relay.example.org", "a"*32)["phone"]
        self.session=Session(self.phone)
        self.nonce=os.urandom(12)

    def packet(self, age=0):
        raw=json.dumps({"time":int(time.time())-age,"data":"private test message"}).encode()
        return self.nonce+AESGCM(bytes.fromhex(self.phone["request"])).encrypt(
            self.nonce,raw,self.session.epoch.encode())

    def test_replay_and_epoch(self):
        packet=self.packet()
        self.assertNotIn(b"private test message",packet)
        self.assertEqual(self.session.open(packet)["data"],"private test message")
        with self.assertRaises(ValueError):
            self.session.open(packet)
        with self.assertRaises(InvalidTag):
            Session(self.phone).open(packet)

    def test_expired_and_modified(self):
        with self.assertRaises(ValueError):
            self.session.open(self.packet(age=180))
        packet=self.packet()
        with self.assertRaises(InvalidTag):
            self.session.open(packet[:-1]+bytes([packet[-1]^1]))

    def test_reply_bound_to_request(self):
        packet=self.session.seal(self.nonce,200,{"ok":True})
        cipher=AESGCM(bytes.fromhex(self.phone["reply"]))
        raw=cipher.decrypt(packet[12:24],packet[24:],self.nonce)
        self.assertEqual(json.loads(raw),[200,{"ok":True}])
        with self.assertRaises(InvalidTag):
            cipher.decrypt(packet[12:24],packet[24:],os.urandom(12))

    def test_config(self):
        for value in ("http://example.org","https://a.b/extra","https://user@example.org","https://127.0.0.1"):
            with self.assertRaises(ValueError):
                configuration(value, "a"*32)

    def test_pinned_address_and_secret_separation(self):
        pin="a"*64
        token="B"*43
        secret="LL1_"+pin+"_"+token
        cfg=configuration("1.2.3.4",secret)
        self.assertEqual(cfg["phone"]["origin"],"https://1.2.3.4")
        self.assertEqual(cfg["phone"]["pin"],pin)
        self.assertNotIn(token,json.dumps(cfg["phone"]))
        for invalid in ("127.0.0.1","10.1.2.3","224.0.0.1","1.2.3.4:8888","https://test.example.org"):
            with self.assertRaises(ValueError):
                configuration(invalid,secret)
        with self.assertRaises(ValueError):
            configuration("https://1.2.3.4","A"*48)
        with patch("relay_client.ssl.get_server_certificate",return_value=ssl.DER_cert_to_PEM_cert(b"wrong")):
            with self.assertRaises(ssl.SSLCertVerificationError):
                pinned_context(cfg["phone"]["origin"],pin)


@unittest.skipUnless(os.name=="nt","Windows DPAPI")
class PairingTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"pairing.bin"
        self.store=Pairing(self.path)
        self.ip=ipaddress.ip_address("127.0.0.1")

    def host(self):
        registry=Projects()
        self.addCleanup(registry.close)
        return SecureHost(self.ip,0,registry,store=self.store)

    def test_immediate_restart(self):
        with self.host() as first:
            token=first.dispatch("/pair","Bearer "+first.code,{})["token"]
            self.assertNotIn(token.encode(),self.path.read_bytes())
            self.assertNotIn(b"PRIVATE KEY",self.path.read_bytes())
            ctx=ssl.create_default_context(cadata=first.identity["cert"])
            threading.Thread(target=first.serve_forever,daemon=True).start()
            try:
                req=urllib.request.Request("https://127.0.0.1:%d/status"%first.server_port,
                                           data=b"{}",headers={"Authorization":"Bearer "+token})
                with urllib.request.urlopen(req,context=ctx,timeout=4) as response:
                    self.assertEqual(response.status,200)
            finally:
                first.shutdown()
        with self.host() as second:
            self.assertEqual(first.server_port,second.server_port)
            self.assertEqual(first.cert,second.cert)
            self.assertEqual(second.dashboard_state()["presence"],"idle")
            second.dispatch("/status","Bearer "+token,{})
            second.renew()
            self.assertFalse(self.path.exists())
        with self.host() as last:
            with self.assertRaises(Problem):
                last.dispatch("/status","Bearer "+token,{})

    def test_atomic_pairing(self):
        with self.host() as host:
            with patch.object(self.store,"save",side_effect=PermissionError),self.assertRaises(Problem):
                host.dispatch("/pair","Bearer "+host.code,{})
            self.assertIsNone(host.token)
            token=host.dispatch("/pair","Bearer "+host.code,{})["token"]
            with patch.object(self.store,"clear",side_effect=PermissionError),self.assertRaises(PermissionError):
                host.renew()
            self.assertEqual(host.token,token)
            self.assertTrue(self.path.exists())
