#!/usr/bin/env python3
"""Opt-in, user-owned QXL/Xfce X11 helper installer. Never changes a display mode."""
import argparse
import base64
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import platform
import pwd
import re
import stat
import subprocess
import sys
import tempfile
import types
import uuid

HELPER_SHA = "ed5bc58b78c9a30769c9d35a192a85d2b32e10d9a0ca3c2339804af8db9ebc0e"
SAFE_HOME = re.compile(r"/(?:[A-Za-z0-9._-]+/)*[A-Za-z0-9._-]+")
DISPLAY = re.compile(r":(?:[0-9]|[1-5][0-9]|6[0-3])(?:\.0)?")
SID = re.compile(r"[A-Za-z0-9_-]{1,32}")
ENV = {"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C"}

class Refused(Exception):
    pass

def verify_payload(helper):
    if not 0 < len(helper) <= 32768 or not hmac.compare_digest(hashlib.sha256(helper).hexdigest(),HELPER_SHA):
        raise Refused("the reviewed QXL helper payload is missing or changed")

def secure_file(path, uid, data=None):
    try:
        fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        return False
    except OSError:
        raise Refused("an existing path is not a safe file") from None
    with os.fdopen(fd,"rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != uid or st.st_mode & 0o022:
            raise Refused("an existing file is not safely owned")
        if data is not None and (st.st_size != len(data) or f.read(len(data)+1) != data):
            raise Refused("an existing file is not the reviewed installer's file")
    return True

class Installer:
    def __init__(self,home,uid,helper):
        verify_payload(helper)
        self.home = Path(home)
        self.uid = uid
        if (not SAFE_HOME.fullmatch(str(home)) or ".." in self.home.parts or
                self.home.resolve(strict=True) != self.home):
            raise Refused("home path is not canonical")
        self.folder = self.home/".local/libexec/mrv-qxl-display-repair"
        self.watcher = self.folder/"qxl_preferred.py"
        self.launcher = self.folder/"watch"
        self.autostart = self.home/".config/autostart/mrv-qxl-preferred.desktop"
        launcher = f"""#!/bin/sh
set -eu
[ "\${{XDG_SESSION_TYPE:-}}" = 'x11' ] || exit 1
umask 077
exec /usr/bin/flock -n -F '{self.folder}/watch.lock' /usr/bin/python3 -I '{self.watcher}' --watch
""".replace("\\$","$")
        desktop = f"""[Desktop Entry]
Type=Application
Name=Mac Remote Viewer QXL resize helper
TryExec={self.launcher}
Exec={self.launcher}
OnlyShowIn=XFCE;
Terminal=false
"""
        self.entries = {self.watcher:(helper,0o600),self.launcher:(launcher.encode(),0o700),
                        self.autostart:(desktop.encode(),0o600)}

    def dirs(self,create=False):
        folders = (self.home,self.home/".local",self.home/".local/libexec",self.folder,
                   self.home/".config",self.autostart.parent)
        for folder in folders:
            try:
                info = folder.lstat()
            except FileNotFoundError:
                if not create:
                    continue
                if folder == self.home:
                    raise Refused("home directory is missing")
                try:
                    folder.mkdir(mode=0o700)
                except FileExistsError:
                    pass
                info = folder.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != self.uid or info.st_mode & 0o022:
                raise Refused("a directory is unsafe or belongs to another user")

    def state(self):
        self.dirs()
        existing = [secure_file(path,self.uid,data) for path,(data,mode) in self.entries.items()]
        return "configured" if all(existing) else ("partial" if any(existing) else "absent")

    @contextlib.contextmanager
    def lock(self):
        target = self.folder/"watch.lock"
        fd = os.open(target,os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_RDWR,0o600)
        try:
            mode = os.fstat(fd)
            if not stat.S_ISREG(mode.st_mode) or mode.st_uid != self.uid or mode.st_mode & 0o077:
                raise Refused("unsafe watcher lock")
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise Refused("stop the existing watcher before changing the installation") from None
            yield
        finally:
            os.close(fd)

    def change(self,install):
        current = self.state()
        if not install and current == "absent":
            return
        self.dirs(True)
        with self.lock():
            self.state()  # refuse every conflict before creating/removing any files
            if not install:
                for path,(data,_) in reversed(list(self.entries.items())):
                    if secure_file(path,self.uid,data):
                        path.unlink()
                return
            new = []
            try:
                for path,(data,mode) in self.entries.items():
                    if secure_file(path,self.uid,data):
                        continue
                    fd,temp = tempfile.mkstemp(prefix=".mrv-",dir=path.parent)
                    try:
                        with os.fdopen(fd,"wb") as out:
                            os.fchmod(out.fileno(),mode)
                            out.write(data)
                        os.link(temp,path,follow_symlinks=False) # exclusive and complete
                        new.append((path,data))
                    finally:
                        os.unlink(temp)
            except (OSError,Refused):
                for path,data in reversed(new):
                    if secure_file(path,self.uid,data):
                        path.unlink()
                raise

def distro():
    if platform.system() != "Linux" or not re.search(r'(?m)^ID=(?:kali|"kali")$',Path("/etc/os-release").read_text()):
        raise Refused("supported guest is Kali Linux Xfce/X11 with a single QXL output")

def run_fixed(*args):
    answer = subprocess.run(args,env=ENV,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,text=True,encoding="ascii",timeout=4,check=True)
    if len(answer.stdout) > 65536:
        raise Refused("system response exceeded its diagnostic bound")
    return answer.stdout

def trusted_desktop():
    raw = run_fixed("/usr/bin/loginctl","list-sessions","--no-legend","--no-pager")
    entries = raw.splitlines()
    if len(entries) > 32:
        raise Refused("too many sessions to select safely")
    result = []
    for row in entries:
        fields = row.split()
        if not fields or not SID.fullmatch(fields[0]):
            continue
        sid = fields[0]
        keys = ("Id","Class","Type","Remote","Active","State","User","Display","Desktop","Seat","Leader")
        record = run_fixed("/usr/bin/loginctl","show-session",sid,"--no-pager",*["--property="+k for k in keys])
        props = dict(x.split("=",1) for x in record.splitlines() if "=" in x)
        if (props.get("Id") == sid and props.get("Class") == "user" and props.get("Type") == "x11"
                and props.get("Remote") == "no" and props.get("Active") == "yes" and props.get("State") == "active"
                and props.get("Desktop","").lower() == "xfce" and props.get("Seat") == "seat0"
                and DISPLAY.fullmatch(props.get("Display","")) and
                re.fullmatch(r"[0-9]{1,9}",props.get("Leader","")) and
                re.fullmatch(r"[0-9]{4,9}",props.get("User",""))):
            result.append((sid,int(props["User"]),props["Display"],props["Leader"]))
    if len(result) != 1:
        raise Refused("no unique active, local, supported Xfce graphical session")
    return result[0]

def agent_available(uid,sid):
    desktop_agent = daemon_agent = False
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        try:
            path = os.readlink(process/"exe")
            if path not in ("/usr/bin/spice-vdagent","/usr/sbin/spice-vdagentd"):
                continue
            status = (process/"status").read_text()
            actual = re.search(r"(?m)^Uid:\s+(\d+)\s+(\d+)\s+",status)
            if not actual:
                continue
            if path == "/usr/sbin/spice-vdagentd" and actual.groups() == ("0","0"):
                daemon_agent = True
            if path == "/usr/bin/spice-vdagent" and actual.groups() == (str(uid),str(uid)):
                cgroup = (process/"cgroup").read_text()
                if re.search(
                        r"/session-"+re.escape(sid)+r"\.scope(?:/|$)", cgroup,re.M):
                    desktop_agent = True
        except (OSError,UnicodeError,IndexError):
            continue
    return desktop_agent and daemon_agent

def check_display(helper):
    verify_payload(helper)
    name = "_mrv_fixed_qxl_helper"
    module = types.ModuleType(name)
    sys.modules[name] = module
    exec(compile(helper,"mrv-qxl-fixed-helper","exec"),module.__dict__)
    try:
        module.LocalXRandR().read()
    except module.Refused:
        raise Refused("cannot verify one active local QXL X11 display") from None

def vm_identity(expected):
    actual = uuid.UUID(Path("/sys/class/dmi/id/product_uuid").read_text().strip())
    if actual.int in (0,(1<<128)-1) or actual != uuid.UUID(expected):
        raise Refused("VM identity did not match")
    return str(actual)

def fingerprint(actual, desktop):
    boot = str(uuid.UUID(Path("/proc/sys/kernel/random/boot_id").read_text().strip()))
    return hashlib.sha256(json.dumps([actual,boot,list(desktop)],separators=(",",":")).encode()).hexdigest()

def managed(action,expected,confirmed):
    if os.geteuid() != 0 or not expected:
        raise Refused("trusted QEMU Guest Agent and VM identity are required")
    distro()
    helper = base64.b64decode(sys.stdin.buffer.read(49153),validate=True)
    verify_payload(helper)
    actual = vm_identity(expected)
    desktop = trusted_desktop()
    sid,uid,display,_ = desktop
    token = fingerprint(actual,desktop)
    if action == "install" and (not confirmed or not hmac.compare_digest(token,confirmed)):
        raise Refused("guest session is no longer the confirmed target")
    if not agent_available(uid,sid):
        return {"version":1,"state":"agentUnavailable","session":token,"uid":uid}
    account = pwd.getpwuid(uid)
    home = Path(account.pw_dir)
    authority = home/".Xauthority"
    if (home != Path("/home")/account.pw_name or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}",account.pw_name)
          or not secure_file(authority,uid)):
        raise Refused("desktop does not have a supported local X authority")
    if (vm_identity(expected) != actual or trusted_desktop() != desktop or
            fingerprint(actual,desktop) != token):
        raise Refused("guest session changed before dropping privileges")
    os.chdir("/")
    os.setgroups([])
    os.setresgid(account.pw_gid,account.pw_gid,account.pw_gid)
    os.setresuid(uid,uid,uid)
    if os.getresuid() != (uid,uid,uid) or os.getresgid() != (account.pw_gid,)*3 or os.getgroups():
        raise Refused("could not drop all elevated guest rights")
    os.environ.clear()
    os.environ.update(ENV,HOME=str(home),XAUTHORITY=str(authority),DISPLAY=display,
                      XDG_SESSION_TYPE="x11",XDG_CURRENT_DESKTOP="XFCE")
    check_display(helper)
    installer = Installer(home,uid,helper)
    if action == "install":
        installer.change(True)
    return {"version":1,"state":installer.state(),"session":token,"uid":uid}

def local(options):
    distro()
    uid = os.getuid()
    if uid < 1000 or uid != os.geteuid() or os.environ.get("XDG_CURRENT_DESKTOP","").lower() != "xfce":
        raise Refused("run in your logged-in Kali Xfce desktop without sudo")
    home = Path(pwd.getpwuid(uid).pw_dir)
    source = Path(__file__).resolve().with_name("qxl_preferred.py")
    with source.open("rb") as f:
        helper = f.read(32769)
    verify_payload(helper)
    if not options.uninstall:
        check_display(helper)
    installer = Installer(home,uid,helper)
    if options.install or options.uninstall:
        if not options.yes:
            raise Refused("rerun with --yes to confirm this user's requested change")
        installer.change(options.install)
    print("User helper / next-login startup:",installer.state(),"(not a live resize test).")

def main():
    p = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    choice = p.add_mutually_exclusive_group()
    choice.add_argument("--check",action="store_true")
    choice.add_argument("--install",action="store_true")
    choice.add_argument("--uninstall",action="store_true")
    choice.add_argument("--managed",choices=("probe","install"),help=argparse.SUPPRESS)
    p.add_argument("--yes",action="store_true")
    p.add_argument("--vm",help=argparse.SUPPRESS)
    p.add_argument("--session",help=argparse.SUPPRESS)
    options = p.parse_args()
    try:
        os.umask(0o077)
        if options.managed:
            report = managed(options.managed,options.vm,options.session)
            print(json.dumps(report,separators=(",",":")))
        else:
            if options.vm or options.session:
                raise Refused("unexpected guest management arguments")
            local(options)
        return 0
    except (Refused,OSError,ValueError,KeyError,subprocess.SubprocessError) as error:
        if options.managed:
            print('{"version":1,"state":"unavailable"}')
            return 0
        print("QXL installer refused:",str(error) if isinstance(error,Refused) else "local verification failed",file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
