"""Read a house, or explicitly replace one validated v1 model via HA WebSocket."""

import argparse
import json
import os
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import websocket


class HA:
    def __init__(self, base, token):
        url = urlsplit(base)
        if url.scheme != "https" and not (
            url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"}
        ):
            raise ValueError("Use HTTPS or local loopback HTTP")
        self.ws = websocket.create_connection(
            ("wss" if url.scheme == "https" else "ws") + "://" + url.netloc + "/api/websocket",
            timeout=12,
        )
        self.seq = 0
        if json.loads(self.ws.recv())["type"] != "auth_required":
            raise ConnectionError("Expected HA authentication challenge")
        self.ws.send(json.dumps({"type": "auth", "access_token": token}))
        auth = json.loads(self.ws.recv())
        if auth["type"] != "auth_ok":
            raise PermissionError("Authentication failed")
        self.version = auth["ha_version"]

    def close(self):
        self.ws.close()

    def call(self, command, **data):
        self.seq += 1
        self.ws.send(json.dumps({"id": self.seq, "type": command, **data}, allow_nan=False))
        result = json.loads(self.ws.recv())
        if result["type"] != "result" or result["id"] != self.seq:
            raise ConnectionError("Unexpected HA response")
        if not result["success"]:
            raise ValueError(result["error"])
        return result["result"]

    def get(self):
        return self.call("quanyu_zhilian/spatial_model/get")

    def query(self, room_id, hops=0, via="connected", kind=None):
        filters={"kind":kind} if kind else {}
        return self.call("quanyu_zhilian/spatial_model/query",room_id=room_id,hops=hops,via=via,**filters)

    def replace(self, model):
        return self.call("quanyu_zhilian/spatial_model/set", model=model)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8123")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--node", help="Physical ID, e.g. room:study, door or ha/<device_id>")
    action.add_argument("--model-only", action="store_true")
    action.add_argument("--replace", type=Path, help="Replace the complete model from JSON")
    action.add_argument("--room")
    parser.add_argument("--via",choices=["connected","adjacent"],default="connected")
    parser.add_argument("--hops",type=int,default=0)
    parser.add_argument("--kind")
    args = parser.parse_args()
    if not args.room and (args.kind or args.hops or args.via!="connected"):
        parser.error("Traversal requires --room")
    with closing(HA(args.url, os.environ["HA_TOKEN"])) as ha:
        if args.room:
            result=ha.query(args.room,args.hops,args.via,args.kind)
        elif args.replace:
            result = ha.replace(json.loads(args.replace.read_text(encoding="utf-8")))
        else:
            result = ha.get()
            if args.node:
                result = result["ha_snapshot"]["house"]["nodes"][args.node]
            elif args.model_only:
                result = result["model"]
        print(json.dumps(result, ensure_ascii=False, indent=2))
