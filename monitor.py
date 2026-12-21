"""Жүйе мониторы («Жүйе» бөлімі, бұрынғы Nitro Monitor) — Acer Nitro ноутбугі үшін.

Негізінен тек оқиды; жалғыз әрекет — kill(): бағдарламаны (аты бойынша) не жеке процесті өшіру,
жүйелік процестер қорғалған. Деректер: psutil (CPU, жады, диск, желі, батарея, процестер),
nvidia-smi (GPU), Windows perf counter (ACPI жылу аймағы).
Өлшеу бетті біреу ашқанда ғана жүреді: IDLE секунд сұрау болмаса тоқтайды,
келесі /api/stats сұрауында қайта басталады (тарих сақталады).
"""
import subprocess
import sys
import threading
import time
from collections import deque

import psutil

INTERVAL = 2.0
HISTORY = 150          # 150 × 2 с = 5 минут
NOWIN = subprocess.CREATE_NO_WINDOW


def run(cmd, timeout=8):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                              creationflags=NOWIN).stdout.strip()
    except Exception:
        return ""


def gpu():
    out = run(["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,"
               "memory.total,power.draw,clocks.gr,pstate", "--format=csv,noheader,nounits"])
    if not out:
        return None
    f = [x.strip() for x in out.splitlines()[0].split(",")]

    def num(x):
        try:
            return float(x)
        except ValueError:
            return None
    return {"name": f[0], "temp": num(f[1]), "util": num(f[2]), "mem_used": num(f[3]),
            "mem_total": num(f[4]), "power": num(f[5]), "clock": num(f[6]), "pstate": f[7]}


def acpi_temp():
    """ACPI жылу аймағы (әкімші құқығынсыз оқылатын жалғыз CPU маңы температурасы)."""
    out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
               "(Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation)"
               " | ForEach-Object { $_.Temperature }"])
    vals = [int(x) - 273.15 for x in out.split() if x.isdigit() and int(x) > 200]
    return round(max(vals), 1) if vals else None


def power_plan():
    out = run(["powercfg", "/getactivescheme"])
    return out.split("(")[-1].rstrip(")").strip() if "(" in out else None


# Өшіруге болмайтын процестер: Windows ядросы, кіру, терезе менеджері, қызметтер және Lamo-ның өзі
PROTECTED = {
    "system", "system idle process", "registry", "secure system", "memcompression", "memory compression",
    "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "lsaiso.exe",
    "svchost.exe", "fontdrvhost.exe", "dwm.exe", "explorer.exe", "sihost.exe", "ctfmon.exe", "audiodg.exe",
    "spoolsv.exe", "wudfhost.exe", "conhost.exe", "runtimebroker.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "shellexperiencehost.exe", "textinputhost.exe", "msmpeng.exe", "nissrv.exe", "securityhealthservice.exe",
}


def own_pids():
    """Lamo-ның өзі және оның ата-процестері (терминал, python) — өшірмейміз."""
    pids = set()
    try:
        p = psutil.Process()
        while p is not None and len(pids) < 6:
            pids.add(p.pid)
            p = p.parent()
    except psutil.Error:
        pass
    return pids


def is_protected(name, pid=None):
    return (name or "").lower() in PROTECTED or (pid is not None and pid in own_pids())


def group(procs):
    """Процестерді бағдарлама аты бойынша топтау: жады мен CPU қосындысы, PID тізімі."""
    own = own_pids()
    g = {}
    for x in procs:
        a = g.setdefault(x["name"].lower(), {"name": x["name"], "n": 0, "mem": 0, "cpu": 0.0, "procs": []})
        a["n"] += 1
        a["mem"] += x["mem"]
        a["cpu"] += x["cpu"]
        a["procs"].append({"pid": x["pid"], "mem": x["mem"], "cpu": round(x["cpu"], 1), "own": x["pid"] in own})
    out = []
    for k, a in g.items():
        a["cpu"] = round(a["cpu"], 1)
        a["procs"].sort(key=lambda y: -y["mem"])
        a["protected"] = k in PROTECTED
        a["own"] = any(y["own"] for y in a["procs"])
        out.append(a)
    return sorted(out, key=lambda a: -a["mem"])


def kill(name=None, pid=None):
    """Бағдарламаны (аты бойынша барлық процесі) немесе бір PID-ті өшіру.
    Алдымен terminate, 3 с ішінде жабылмағанын kill. Қорғалғандарға тимейді."""
    own = own_pids()
    if pid is not None:
        try:
            targets = [psutil.Process(int(pid))]
        except (psutil.Error, ValueError):
            return {"ok": False, "error": "процесс табылмады"}
    elif name:
        targets = [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == name.lower()]
    else:
        return {"ok": False, "error": "атау не PID керек"}
    if not targets:
        return {"ok": False, "error": "процесс табылмады"}
    done, denied, skipped = 0, 0, 0
    live = []
    for p in targets:
        try:
            if p.pid in own or (p.name() or "").lower() in PROTECTED:
                skipped += 1
                continue
            p.terminate()
            live.append(p)
        except psutil.NoSuchProcess:
            done += 1
        except psutil.AccessDenied:
            denied += 1
        except psutil.Error:
            denied += 1
    gone, alive = psutil.wait_procs(live, timeout=3)
    done += len(gone)
    for p in alive:
        try:
            p.kill()
            done += 1
        except psutil.NoSuchProcess:
            done += 1
        except psutil.Error:
            denied += 1
    return {"ok": done > 0, "done": done, "denied": denied, "skipped": skipped}


class Sampler:
    def __init__(self):
        self.lock = threading.Lock()
        self.hist = deque(maxlen=HISTORY)
        self.snap = {}
        self.slow = {"gpu": None, "acpi": None, "plan": None, "t": 0}
        self.static = {
            "host": psutil.os.environ.get("COMPUTERNAME", ""),
            "cores": psutil.cpu_count(logical=False), "threads": psutil.cpu_count(),
            "ram_total": psutil.virtual_memory().total, "boot": psutil.boot_time(),
        }
        self.net0 = psutil.net_io_counters()
        self.disk0 = psutil.disk_io_counters()
        self.t0 = time.time()
        self.seen = time.time()
        psutil.cpu_percent(percpu=True)
        for p in psutil.process_iter():
            try:
                p.cpu_percent()
            except psutil.Error:
                pass

    def _slow(self):
        # GPU және температура әр 4 секунд сайын, қуат жоспары әр 30 секунд
        now = time.time()
        g, a = gpu(), acpi_temp()
        with self.lock:
            self.slow["gpu"], self.slow["acpi"] = g, a
            if now - self.slow["t"] > 30:
                self.slow["plan"], self.slow["t"] = power_plan(), now

    def tick(self):
        now = time.time()
        dt = max(0.5, now - self.t0)
        per = psutil.cpu_percent(percpu=True)
        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        net, dio = psutil.net_io_counters(), psutil.disk_io_counters()
        freq = psutil.cpu_freq()
        bat = psutil.sensors_battery()
        procs = []
        for p in psutil.process_iter():
            try:
                with p.oneshot():   # қорғалған процестерде CPU мен жадты бір сұраумен алады
                    procs.append({"pid": p.pid, "name": p.name() or "?",
                                  "cpu": p.cpu_percent() / (self.static["threads"] or 1),
                                  "mem": p.memory_info().rss})
            except psutil.Error:
                pass
        procs = [x for x in procs if x["pid"] != 0]
        apps = group(procs)
        top_cpu = sorted(procs, key=lambda x: -x["cpu"])[:8]
        top_mem = sorted(procs, key=lambda x: -x["mem"])[:8]
        disks = []
        for part in psutil.disk_partitions(all=False):
            try:
                u = psutil.disk_usage(part.mountpoint)
                disks.append({"mount": part.mountpoint, "total": u.total, "used": u.used, "pct": u.percent})
            except (PermissionError, OSError):
                pass
        with self.lock:
            slow = dict(self.slow)
        cpu = sum(per) / len(per)
        g = slow["gpu"] or {}
        snap = {
            "time": now, "cpu": round(cpu, 1), "per": [round(x) for x in per],
            "freq": round(freq.current) if freq else None,
            "ram": {"used": vm.used, "total": vm.total, "pct": vm.percent},
            "swap": {"used": sw.used, "total": sw.total, "pct": sw.percent},
            "net": {"down": (net.bytes_recv - self.net0.bytes_recv) / dt, "up": (net.bytes_sent - self.net0.bytes_sent) / dt},
            "disk_io": {"read": (dio.read_bytes - self.disk0.read_bytes) / dt, "write": (dio.write_bytes - self.disk0.write_bytes) / dt} if dio and self.disk0 else None,
            "battery": {"pct": round(bat.percent), "plugged": bat.power_plugged,
                        "secs": bat.secsleft if bat.secsleft not in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN) else None} if bat else None,
            "gpu": slow["gpu"], "acpi": slow["acpi"], "plan": slow["plan"],
            "disks": disks, "top_cpu": top_cpu, "top_mem": top_mem, "nproc": len(procs), "apps": apps,
        }
        self.net0, self.disk0, self.t0 = net, dio, now
        point = {"t": now, "cpu": snap["cpu"], "ram": vm.percent, "gpu": g.get("util"), "gtemp": g.get("temp"),
                 "acpi": slow["acpi"], "down": snap["net"]["down"], "up": snap["net"]["up"]}
        with self.lock:
            self.snap = snap
            self.hist.append(point)

    def loop(self):
        n = 0
        while time.time() - self.seen < IDLE:
            try:
                if n % 2 == 0:
                    threading.Thread(target=self._slow, daemon=True).start()
                self.tick()
            except Exception as e:  # сервер құламауы керек
                print("sample error:", e, file=sys.stderr)
            n += 1
            time.sleep(INTERVAL)

    def payload(self):
        self.seen = time.time()
        with self.lock:
            return {"static": self.static, "now": self.snap, "history": list(self.hist)}


IDLE = 60

_sampler = None
_lock = threading.Lock()


def stats():
    """/api/stats жауабы. Өлшеуші тоқтап тұрса, іске қосады."""
    global _sampler
    with _lock:
        s = _sampler
        if s is None:
            s = _sampler = Sampler()
            s._slow()
            s.tick()
            s.thread = None
        if s.thread is None or not s.thread.is_alive():
            s.seen = time.time()
            s.thread = threading.Thread(target=s.loop, daemon=True)
            s.thread.start()
    return s.payload()
