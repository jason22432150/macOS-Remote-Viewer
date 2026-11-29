#!/usr/bin/env python3
"""Test-only deterministic compressed Display Channel frames over real TLS/auth.

The genuine libspice-server backend creates a primary surface but never
submits a QXL draw. A local relay injects valid synthetic stream messages,
not a claim of real guest encoder negotiation or AppKit/Metal rendering.
"""
import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import os
import select
import socket
import ssl
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("wire",HERE/"test-spice-receive-wire.py")
wire=importlib.util.module_from_spec(spec)
spec.loader.exec_module(wire)
auth=wire.auth
COLORS=("red","green","blue")
REPEATS=6
MAX_FRAME=1024*1024

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def fixtures(root, codec):
    result=[]
    for color in COLORS:
        path=root/f"{codec}-{color}.fixture"
        source={"red":"red","green":"lime","blue":"blue"}[color]
        cmd=["ffmpeg","-nostdin","-v","error","-f","lavfi","-i",
             f"color=c={source}:s=640x480:r=5","-frames:v","1","-an","-threads","2"]
        if codec=="mjpeg":
            cmd+=["-c:v","mjpeg","-q:v","2","-pix_fmt","yuvj420p","-f","mjpeg"]
        else:
            cmd+=["-c:v","libx264","-preset","ultrafast","-tune","zerolatency",
                  "-pix_fmt","yuv420p","-x264-params","repeat-headers=1:aud=1",
                  "-f","h264"]
        subprocess.run([*cmd,str(path)],check=True,timeout=30)
        raw=path.read_bytes()
        if not 0<len(raw)<=MAX_FRAME:
            raise ValueError("invalid synthetic frame size")
        result.append(raw)
    return result

def mini(kind, body):
    if not 0<=kind<=65535 or len(body)>MAX_FRAME+64:
        raise ValueError("invalid mini-frame")
    return struct.pack("<HI",kind,len(body))+body

def create_body(codec, flags):
    # Exact packed spice-gtk 0.43 spice.proto: enum8 flags/codec/clip.
    return struct.pack("<IIBBQIIIIiiiiB",0,0,flags,codec,0,640,480,640,480,0,0,480,640,0)

class Clock:
    def __init__(self):
        self.lock=threading.Lock()
        self.sample=None
    def set(self,value):
        with self.lock:
            self.sample=(value,time.monotonic())
    def now(self):
        with self.lock:
            if self.sample is None:
                raise ValueError("missing real MAIN multimedia time")
            value,when=self.sample
            return (value+int((time.monotonic()-when)*1000)+400)&0xffffffff

def ready(sock):
    return bool(sock.pending() or select.select([sock],[],[],0)[0])

def read_mini_header(peer, size, stream_finished):
    """Only a frame-boundary EOF after STREAM_DESTROY is normal teardown."""
    header=bytearray()
    while len(header)<size:
        chunk=peer.recv(size-len(header))
        if not chunk:
            if not header and stream_finished.is_set():
                return None
            raise ValueError("backend EOF before stream completion or inside mini-header")
        header.extend(chunk)
    return bytes(header)

def channel(raw, backend_port, context, upstream, layout, codec, frames, clock, stop, stream_finished):
    (link_size,type_off,cc,co,sc,so,mini_size,size_off,mini_bit,main_type,display_type,
     init_type,time_type,surface_type,create_type,data_type,destroy_type,flags,mjpeg,h264)=layout
    with raw:
        raw.settimeout(5)
        with context.wrap_socket(raw,server_side=True) as client:
            with socket.create_connection(("127.0.0.1",backend_port),timeout=5) as upstream_raw:
                with upstream.wrap_socket(upstream_raw,server_hostname="mrv-ci.test") as server:
                    request=wire.relay_link(client,server)
                    reply=wire.relay_link(server,client)
                    channel_type=request[type_off]
                    if channel_type not in (main_type,display_type):
                        raise ValueError("unexpected native channel")
                    if (wire.word(reply,0)!=0 or not wire.capability(request,cc,co,mini_bit)
                            or not wire.capability(reply,sc,so,mini_bit)):
                        raise ValueError("expected real mini-header link")
                    wire.forward_auth(client,server)
                    surface=False
                    sent=0
                    created=False
                    destroyed=False
                    next_send=None
                    deadline=time.monotonic()+24
                    while not stop.is_set() and time.monotonic()<deadline:
                        now=time.monotonic()
                        if channel_type==display_type and next_send is not None and now>=next_send:
                            if not created:
                                client.sendall(mini(create_type,create_body(mjpeg if codec=="mjpeg" else h264,flags)))
                                created=True
                            if sent<len(frames)*REPEATS:
                                data=frames[sent//REPEATS]
                                client.sendall(mini(data_type,struct.pack("<III",0,clock.now(),len(data))+data))
                                sent+=1
                                next_send=now+(.2 if sent<len(frames)*REPEATS else 1.0)
                            elif not destroyed:
                                client.sendall(mini(destroy_type,struct.pack("<I",0)))
                                destroyed=True
                                stream_finished.set()
                                next_send=None
                        if ready(server):
                            header=read_mini_header(server,mini_size,stream_finished)
                            if header is None:
                                break
                            kind,size=struct.unpack("<HI",header)
                            if size>MAX_FRAME:
                                raise ValueError("unexpected real backend frame size")
                            body=wire.link.read_exact(server,size)
                            if channel_type==main_type and kind==init_type:
                                if len(body)!=32:
                                    raise ValueError("unexpected main init layout")
                                clock.set(struct.unpack_from("<I",body,24)[0])
                            elif channel_type==main_type and kind==time_type:
                                if len(body)!=4:
                                    raise ValueError("unexpected main time layout")
                                clock.set(struct.unpack("<I",body)[0])
                            elif channel_type==display_type and kind==surface_type:
                                if surface:
                                    raise ValueError("unexpected second primary surface")
                                surface=True
                                next_send=time.monotonic()+.5
                            if channel_type==display_type and created and (kind in (create_type,data_type,destroy_type) or 302<=kind<=313):
                                raise ValueError("backend drew or streamed after synthetic stream creation")
                            client.sendall(header+body)
                        if ready(client):
                            try:
                                incoming=client.recv(65536)
                            except (ssl.SSLEOFError,ConnectionResetError):
                                break
                            if not incoming:
                                break
                            server.sendall(incoming)
                        stop.wait(.005)
                    return {"type":channel_type,"surface":surface,"created":created,
                            "frames_sent":sent,"destroyed":destroyed}

def run_case(app, root, fixture, exe, layout, codec, frames, reduced):
    root.mkdir()
    cert=root.parent
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1",0))
        backend_port=reserve.getsockname()[1]
    log=root/"server.log"
    with log.open("wb") as out, socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        listener.listen(2)
        listener.settimeout(12)
        server=subprocess.Popen([str(fixture),str(backend_port),str(cert/"trusted.pem"),
                                 str(cert/"server.pem"),str(cert/"server.key"),auth.tls.TICKET,
                                 "stream-idle"],stdout=out,stderr=subprocess.STDOUT)
        stop=threading.Event()
        stream_finished=threading.Event()
        try:
            deadline=time.monotonic()+10
            while "READY" not in log.read_text(errors="replace").splitlines():
                if server.poll() is not None or time.monotonic()>=deadline:
                    raise RuntimeError("stream server not ready")
                time.sleep(.05)
            context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version=ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(cert/"server.pem",cert/"server.key")
            upstream=auth.tls.strict_client_context(cert/"trusted.pem")
            clock=Clock()
            env={k:v for k,v in os.environ.items() if not k.startswith(("DYLD_","GST_","OPENSSL_")) and
                 k.lower() not in ("http_proxy","https_proxy","all_proxy","no_proxy","spice_proxy")}
            plugins=app/"Contents/Resources/gstreamer-1.0"
            scanner=app/"Contents/MacOS/gst-plugin-scanner"
            env.update(PATH="/usr/bin:/bin:/usr/sbin:/sbin",NO_PROXY="127.0.0.1",
                       GST_PLUGIN_PATH_1_0=str(plugins),GST_PLUGIN_SYSTEM_PATH_1_0="",
                       GST_PLUGIN_PATH="",GST_PLUGIN_SYSTEM_PATH="",GST_PLUGIN_SCANNER=str(scanner),
                       GST_PLUGIN_SCANNER_1_0=str(scanner),GST_REGISTRY=str(root/"registry.bin"),
                       SPICE_DEBUG="1",G_MESSAGES_DEBUG="all",DYLD_PRINT_LIBRARIES="1")
            def relay():
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as workers:
                    tasks=[]
                    for _ in range(2):
                        raw,addr=listener.accept()
                        if addr[0]!="127.0.0.1":
                            raw.close()
                            raise ValueError("nonloopback connection")
                        tasks.append(workers.submit(channel,raw,backend_port,context,upstream,layout,codec,frames,clock,stop,stream_finished))
                    return [task.result(timeout=27) for task in tasks]
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(relay)
                try:
                    result=subprocess.run([str(exe),str(cert/"trusted.pem"),str(listener.getsockname()[1])],
                                          cwd=root,env=env,capture_output=True,text=True,timeout=25)
                finally:
                    stop.set()
                print(result.stdout[-5000:],flush=True)
                try:
                    observed=future.result(timeout=30)
                except Exception:
                    print(result.stderr[-6000:],flush=True)
                    raise
            required=[f"MRV_STREAM_PRIMARY color={n} pixels=307200" for n in (1,2,3)]
            lines=result.stdout.splitlines()
            trace=result.stderr.splitlines()
            library=app/"Contents/Frameworks/libspice-client-glib-2.0.8.dylib"
            loads=[line for line in trace if line.startswith("dyld[") and ": <" in line]
            display=[row for row in observed if row["type"]==layout[10]]
            if (result.returncode or [line for line in lines if line.startswith("MRV_STREAM_PRIMARY ")]!=required
                    or lines.count("MRV_NATIVE_COMPRESSED_STREAM_OK")!=1
                    or len(display)!=1 or not display[0]["surface"] or not display[0]["created"]
                    or display[0]["frames_sent"]!=len(frames)*REPEATS or not display[0]["destroyed"]
                    or sorted(row["type"] for row in observed)!=sorted(layout[9:11])
                    or not any(line.rstrip().endswith(str(library.resolve())) for line in loads)
                    or any("/opt/homebrew/" in line or "/usr/local/" in line for line in loads)
                    or (reduced and any("libgstlibav.dylib" in line or "libavcodec." in line for line in loads))):
                print(result.stderr[-8000:],flush=True)
                raise ValueError("native compressed Display Channel regression failed")
            backend=log.read_text(errors="replace").splitlines()
            if any(backend.count(marker)!=1 for marker in ("MAIN_INITIALIZED tls=1","DISPLAY_INITIALIZED tls=1")):
                raise ValueError("backend TLS channels not established")
            return {"codec":codec,"frames_sent":display[0]["frames_sent"],
                    "validated_color_frames":3,"pixels_per_color":307200,
                    "fixture_sha256":[sha(data) for data in frames],
                    "decoder_diagnostics":[line[:300] for line in trace+lines
                        if "A new element was added to Gstreamer's pipeline" in line][:60],
                    "status":"passed"}
        finally:
            if server.poll() is None:
                server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
            print(log.read_text(errors="replace")[-2500:],flush=True)

def main():
    p=argparse.ArgumentParser()
    for name in ("baseline","reduced","output"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    a.output.mkdir()
    rows=[]
    with tempfile.TemporaryDirectory(prefix="mrv-compressed-spice-") as raw:
        root=Path(raw)
        auth.tls.create_certificates(root)
        fixture=root/"server"
        auth.compile_fixture(fixture)
        payloads={codec:fixtures(root,codec) for codec in ("mjpeg","h264")}
        for variant,app in (("baseline",a.baseline.resolve()),("pruned",a.reduced.resolve())):
            exe=root/(variant+"-probe")
            auth.compile_native_probe(app,exe,source="spice-native-stream.c")
            layout=tuple(map(int,subprocess.check_output([str(exe),"--layout"],text=True,timeout=10).split()))
            if len(layout)!=20 or layout[0]!=wire.LINK.size or layout[1]!=4 or layout[6:8]!=(6,2):
                raise ValueError("unexpected installed protocol layout")
            for codec,frames in payloads.items():
                row=run_case(app,root/f"{variant}-{codec}",fixture,exe,layout,codec,frames,variant=="pruned")
                rows.append({"variant":variant,**row})
                print("MRV_SPICE_COMPRESSED_STREAM "+json.dumps(rows[-1],sort_keys=True),flush=True)
    report={"schema":1,"scope":"native-spice-synthetic-compressed-wire-test-only","release_ready":False,
            "results":rows,"limitations":["Real TLS and native display parser, synthetic injected compressed frames.",
              "No real guest encoder, AppKit/Metal, or hardware utilization assertion.",
              "Three full color transitions, not all presented frame counts."]}
    (a.output/"spice-stream-evidence.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")

if __name__=="__main__":
    main()
