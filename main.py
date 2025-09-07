#!/usr/bin/env python3
import time
import requests
from rich.console import Console
from rich.table import Table
from rich.live import Live
from rich.text import Text

BASE_URL = "http://192.168.1.1"

URLS = {
    "pkts": f"{BASE_URL}/boaform/getASPdata/E8BPktStatsList",
    "wifi": f"{BASE_URL}/boaform/getASPdata/new_wirelessSendRecvInfo",
    "dhcp": f"{BASE_URL}/boaform/getASPdata/E8BDhcpClientList",
}

console = Console()

# ------------------------------------------------------------------
# tiny parsers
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
    # <tr><td>SSID1</td><td>5542360</td><td>1101734730</td><td>...</td></tr>
    cols = [c.strip("<>/td") for c in text.split("<td>") if c.strip()]
    wifi = {}
    # walk through cells until we find the first integer
    it = iter(cols)
    for cell in it:
        if cell.isdigit():
            wifi["txpkt"] = int(cell)
            break
    # continue grabbing the next 3 numeric cells
    for k in ["txbyte", "rxpkt", "rxbyte"]:
        for cell in it:
            if cell.isdigit():
                wifi[k] = int(cell)
                break
    wifi["ssid"] = cols[0] if cols else "SSID1"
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
        devs.append(data)
    return devs


# ------------------------------------------------------------------
# pretty tables
# ------------------------------------------------------------------
def build_port_table(ports, old):
    t = Table(title="Port statistics")
    t.add_column("Port")
    for col in ["rx pkt", "rx byte", "tx pkt", "tx byte"]:
        t.add_column(col, justify="right")
    for name, p in ports.items():
        prev = old.get(name, {})
        row = [name]
        for k in ["rx_packets", "rx_bytes", "tx_packets", "tx_bytes"]:
            val = p.get(k, 0)
            old_val = prev.get(k, 0)
            txt = Text(str(val))
            if val != old_val:
                txt.stylize("bold magenta")
            row.append(txt)
        t.add_row(*row)
    return t


def build_wifi_table(wifi, old):
    t = Table(title="Wireless SSID1")
    t.add_column("")
    t.add_column("TX pkt", justify="right")
    t.add_column("TX byte", justify="right")
    t.add_column("RX pkt", justify="right")
    t.add_column("RX byte", justify="right")
    row = []
    for k in ["txpkt", "txbyte", "rxpkt", "rxbyte"]:
        val = wifi.get(k, 0)
        old_val = old.get(k, 0)
        txt = Text(str(val))
        if val != old_val:
            txt.stylize("bold cyan")
        row.append(txt)
    t.add_row("SSID1", *row)
    return t


def build_dhcp_table(devices):
    t = Table(title="DHCP clients")
    t.add_column("IP")
    t.add_column("MAC")
    t.add_column("Name")
    t.add_column("Live (s)")
    for d in devices:
        t.add_row(
            d.get("ipAddr", ""),
            d.get("macAddr", ""),
            d.get("devname", ""),
            d.get("liveTime", ""),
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
                grid.add_row(build_port_table(ports, old_ports))
                grid.add_row(build_wifi_table(wifi, old_wifi))
                grid.add_row(build_dhcp_table(dhcp))

                live.update(grid)

                old_ports = ports
                old_wifi = wifi
                time.sleep(1)
    except KeyboardInterrupt:
        console.print("\n[bold green]Bye![/bold green]")


if __name__ == "__main__":
    main()