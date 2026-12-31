"""A pretend Tenda router speaking the same protocol. All names and addresses are invented."""
import base64, copy, hashlib, json
from aiohttp import web
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

IV = b"EU5H62G9ICGRNI43"
SIGN = "0123456789abcdef"

def crypt(data):
    p = padding.PKCS7(128).padder(); e = Cipher(algorithms.AES(SIGN.encode()), modes.CBC(IV)).encryptor()
    return base64.b64encode(e.update(p.update(json.dumps(data).encode()) + p.finalize()) + e.finalize()).decode()

def plain(text):
    d = Cipher(algorithms.AES(SIGN.encode()), modes.CBC(IV)).decryptor(); u = padding.PKCS7(128).unpadder()
    return json.loads(u.update(d.update(base64.b64decode(text)) + d.finalize()) + u.finalize())

def dev(name, mac, ip, sn, band="5G"):
    return {"hostname": name, "mac": mac, "ip": ip, "connectType": band, "deviceRate": "866", "upSpeed": "1.5",
            "downSpeed": "20", "connectTime": "3600", "accessNode": {"sn": sn, "ip": "192.168.77.2" if sn == "S2" else "192.168.77.1", "mac": f"02:00:00:00:00:{sn[-1]}0"}}

DATA = {
    "meshTopo": {"sn": "S1", "nodeName": "Hall", "nodeType": "controller", "connectStatus": "Connected", "connectType": "wire", "childNode": [
        {"sn": "S2", "nodeName": "Study", "nodeType": "agent", "connectStatus": "Connected", "connectType": "5G", "signal": "-55", "childNode": [
            {"sn": "S3", "nodeName": "Shed", "nodeType": "agent", "connectStatus": "Disconnected", "childNode": []}]}]},
    "deviceList": [{"sn": "S1", "nodeName": "Hall", "nodeType": "controller", "onlineList": [
        dev("Phone", "AA:BB:CC:00:00:01", "192.168.77.50", "S1"), dev("Lamp", "aa:bb:cc:00:00:02", "192.168.77.51", "S2", "2.4G")],
        "guestList": [dev("Visitor", "aa:bb:cc:00:00:03", "192.168.77.60", "S2")]}],
    "wanStatus": {"connectStatus": "Connected", "wanIp": "203.0.113.5"},
    "staticIPList": [{"hostname": "Screen", "ip": "192.168.77.70", "mac": "AA:BB:CC:00:00:09", "extra": "keep"}],
    "lanCfg": {"lanIP": "192.168.77.1", "lanMask": "255.255.255.0"},
}

class Fake:
    def __init__(self, password="right"):
        self.hash = hashlib.md5(password.encode()).hexdigest().upper()
        self.data = copy.deepcopy(DATA); self.left = 5; self.locked = False
        self.stok = None; self.n = 0; self.attempts = 0; self.saves = []; self.save_code = 0; self.ignore_saves = False

    def app(self):
        app = web.Application()
        app.router.add_get("/goform/loginInfo", self.info); app.router.add_post("/login/Auth", self.auth)
        app.router.add_get("/goform/stokCfg", self.cfg)
        app.router.add_route("*", "/{stok:;stok=.*}/goform/{what}", self.module)
        return app

    async def info(self, _):
        return web.json_response({"loginInfo": {"isLocked": self.locked, "leftTimes": self.left, "time": 300}})
    async def auth(self, req):
        self.attempts += 1
        body = json.loads(await req.text())
        if body != {"userName": "admin", "password": self.hash}:
            self.left -= 1
            return web.json_response({"errCode": 1})
        self.n += 1; self.stok = f"t{self.n}"
        return web.json_response({"errCode": 0, "sign": SIGN, "stok": self.stok})
    async def cfg(self, _):
        return web.Response(text="<!DOCTYPE html>")
    async def module(self, req):
        if req.match_info["stok"] != f";stok={self.stok}":
            return web.Response(text="<!DOCTYPE html>login")
        names = req.query["modules"].split(",")
        if req.method == "GET":
            return web.json_response({"data": crypt({m: self.data[m] for m in names if m in self.data})})
        body = plain(json.loads(await req.text())["data"])
        assert list(body) == names
        self.saves.append(body)
        if "staticIPList" in body and not self.save_code and not self.ignore_saves:
            self.data["staticIPList"] = body["staticIPList"]
        return web.json_response({"data": crypt({"errCode": self.save_code})})
