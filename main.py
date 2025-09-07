#!/usr/bin/env python3
import time
import requests
from rich.console import Console
from rich.table import Table
from rich.live import Live
from rich.text import Text
import platform
import subprocess
import os

BASE_URL = "http://192.168.1.1"

URLS = {
    "pkts": f"{BASE_URL}/boaform/getASPdata/E8BPktStatsList",
    "wifi": f"{BASE_URL}/boaform/getASPdata/new_wirelessSendRecvInfo",
    "dhcp": f"{BASE_URL}/boaform/getASPdata/E8BDhcpClientList",
}

console = Console()

# ------------------------------------------------------------------
# pretty helpers
# ------------------------------------------------------------------
def _human_bytes(b: int) -> str:
    """Return 176247614 → '168.1 MB'"""
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} TB"


def _sec_to_hmm(s: str) -> str:
    """'84857' → '23:34'  (hours:minutes)"""
    try:
        s = int(s)
    except ValueError:
        return s
    h, m = divmod(s, 3600)
    return f"{h}:{m:02d}"


# ------------------------------------------------------------------
# parsers
# ------------------------------------------------------------------
def parse_stats(text: str):
    ports = {}
    for line in text.splitlines():
        if not line.startswith("#MJ_E8BPktStatsList"):
            continue
        parts = line[line.find("(") + 1 : line.find(")")].split("/")
        data = {}
        for kv in parts:
            if "=" not in kv:
                continue
            k, v = kv.split("=", 1)
            data[k] = int(v) if v.isdigit() else v
        ports[data["ifname"]] = data
    return ports


def parse_wifi(text: str):
    # <tr><td>SSID1</td><td>5619590</td><td>1112416383</td><td>1526</td><td>2</td><td>7599059</td><td>577894960</td><td>0</td><td>0</td></tr>
    # Interface	Packets (Recv)	Bytes (Recv)	Errors (Recv)	Dropped (Recv)	Packets (Send)	Bytes (Send)	Errors (Send)	Dropped (Send)
    cols = [c.strip("<>/td") for c in text.split("<td>") if c.strip()]
    if len(cols) < 9:
        return {}
    names = ["ssid", "txpkt", "txbyte", "txerr", "txdrop", "rxpkt", "rxbyte", "rxerr", "rxdrop"]
    wifi = {}
    for idx, name in enumerate(names):
        try:
            wifi[name] = int(cols[idx]) if idx > 0 else cols[idx]
        except ValueError:
            wifi[name] = 0
    return wifi


def parse_dhcp(text: str):
    devs = []
    for line in text.splitlines():
        if not line.startswith("#MJ_E8BDhcpClientList"):
            continue
        parts = line[line.find("(") + 1 : line.find(")")].split("/")
        data = {}
        for kv in parts:
            if "=" not in kv:
                continue
            k, v = kv.split("=", 1)
            data[k] = v
        data["liveTime"] = _sec_to_hmm(data.get("liveTime", ""))
        devs.append(data)
    return devs


# ------------------------------------------------------------------
# pretty tables
# ------------------------------------------------------------------
def build_port_table(ports, old):
    t = Table(title="Port statistics")
    t.add_column("Port")
    for col in ["TX Mbps", "TX MB", "RX Mbps", "RX MB"]:
        t.add_column(col, justify="right")
    for name, p in ports.items():
        prev = old.get(name, {})
        # compute delta over 1 s → Mbps
        rx_b, tx_b = p.get("rx_bytes", 0), p.get("tx_bytes", 0)
        old_rx, old_tx = prev.get("rx_bytes", 0), prev.get("tx_bytes", 0)
        rx_mbps = (rx_b - old_rx) * 8 / 1_000_000
        tx_mbps = (tx_b - old_tx) * 8 / 1_000_000
        t.add_row(
            name,
            f"{rx_mbps:.1f}",
            _human_bytes(rx_b),
            f"{tx_mbps:.1f}",
            _human_bytes(tx_b),
        )
    return t


def build_wifi_table(wifi, old):
    t = Table(title="Wireless SSID1")
    t.add_column("")
    t.add_column("TX pkt", justify="right")
    t.add_column("TX MB", justify="right")
    t.add_column("TX Mbps", justify="right")
    t.add_column("TX err", justify="right")
    t.add_column("TX drop", justify="right")
    t.add_column("RX pkt", justify="right")
    t.add_column("RX MB", justify="right")
    t.add_column("RX Mbps", justify="right")
    t.add_column("RX err", justify="right")
    t.add_column("RX drop", justify="right")

    prev = old or {}
    tx_b, rx_b = wifi.get("txbyte", 0), wifi.get("rxbyte", 0)
    old_tx, old_rx = prev.get("txbyte", 0), prev.get("rxbyte", 0)
    tx_mbps = (tx_b - old_tx) * 8 / 1_000_000
    rx_mbps = (rx_b - old_rx) * 8 / 1_000_000

    t.add_row(
        wifi.get("ssid", "SSID1"),
        str(wifi.get("txpkt", 0)),
        _human_bytes(tx_b),
        f"{tx_mbps:.1f}",
        f"{wifi.get('txerr', 0)}",
        f"{wifi.get('txdrop', 0)}",
        str(wifi.get("rxpkt", 0)),
        _human_bytes(rx_b),
        f"{rx_mbps:.1f}",
        f"{wifi.get('rxerr', 0)}",
        f"{wifi.get('rxdrop', 0)}",
    )
    return t

def ping(ip: str, timeout: int = 1000) -> bool:
    """
    Cross-platform one-shot ping.
    Returns True if host answered, else False.
    """
    param = "-n" if platform.system().lower() == "windows" else "-c"
    cmd = ["ping", param, "1", "-w", str(timeout), ip]
    with open(os.devnull, "w") as DEVNULL:
        return subprocess.call(cmd, stdout=DEVNULL, stderr=DEVNULL) == 0

def build_dhcp_table(devices):
    t = Table(title="DHCP clients  (pinging every cycle)")
    t.add_column("IP")
    t.add_column("MAC")
    t.add_column("Name")
    t.add_column("Live")
    t.add_column("Status")
    for d in devices:
        ip = d.get("ipAddr", "")
        ok = ping(ip)
        status = Text("✔ Online", style="bold green") if ok else Text("✘ Offline", style="bold red")
        t.add_row(
            ip,
            d.get("macAddr", ""),
            d.get("devname", ""),
            d.get("liveTime", ""),
            status,
        )
    return t



# ------------------------------------------------------------------
# main loop
# ------------------------------------------------------------------
def main():
    old_ports = {}
    old_wifi = {}
    try:
        with Live(console=console, refresh_per_second=4) as live:
            while True:
                try:
                    ports = parse_stats(requests.get(URLS["pkts"], timeout=3).text)
                    wifi = parse_wifi(requests.get(URLS["wifi"], timeout=3).text)
                    dhcp = parse_dhcp(requests.get(URLS["dhcp"], timeout=3).text)
                except requests.RequestException as e:
                    console.print(f"[red]Request failed: {e}[/red]")
                    time.sleep(1)
                    continue

                grid = Table.grid(padding=1)
                grid.add_column()
                grid.add_row(build_wifi_table(wifi, old_wifi))
                grid.add_row(build_port_table(ports, old_ports))
                grid.add_row(build_dhcp_table(dhcp))

                live.update(grid)

                old_ports = ports
                old_wifi = wifi
                time.sleep(1)
    except KeyboardInterrupt:
        console.print("\n[bold green]Bye![/bold green]")


if __name__ == "__main__":
    main()