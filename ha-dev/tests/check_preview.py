import os
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

with ThreadingHTTPServer(("127.0.0.1",0),partial(SimpleHTTPRequestHandler,directory="../demo/site")) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    os.environ["QYZL_DEMO_URL"]=f"http://127.0.0.1:{server.server_port}"
    os.environ["QYZL_EXPECTED_BUILD"]="mercado-type-a-p1-r4"
    for script in ["two_rooms_preview","verify_residential_rework"]:
        subprocess.run(["node","tests/"+script+".cjs","dist/two-rooms/preview"],check=True)
    server.shutdown()
