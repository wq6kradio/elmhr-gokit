#!/usr/bin/env python3
# ELMHR go-kit quick card builder -- Copyright 2026 Don Chase, WQ6K
"""Writes quick-card.html (one Letter page, large print, QR code to the menu). Usage: build-quick-card.py OUT.html"""
import sys, segno

URL = "http://elmhr-pi.local:8090"
QR = segno.make(URL, error="m").svg_inline(scale=7, border=1)

ROWS = [
    ("#1f7a4d", "#fff", "N7GWK-10 &nbsp; 145.630", "<b>Check Winlink mail.</b> Tap the top (nearest) one, then OK. Wait 1 to 3 minutes."),
    ("#1f7a4d", "#fff", "Coordination &nbsp;145.490 &minus;", "<b>Incident channel:</b> tap to tune the radio, ready to talk. The bar at the top shows which channel you are on."),
    ("#1f7a4d", "#fff", "Log it &nbsp;(Net check-in)", "<b>Net check-in:</b> tap a call on the list, or type a call (and a note), then Log it."),
    ("#f5b73b", "#111", "&#9993; 2 NEW MESSAGES", "Mail came in. <b>Tap the yellow bar</b> to read it."),
    ("#2f63c9", "#fff", "APRS tracking", "Sends your position on 144.390 and opens the map. First time only, the map asks for a port: choose KISS over TCP, localhost, 8001."),
    ("#5a3fa0", "#fff", "Voice FM - mic on", "<b>Talk on the radio.</b> Use this if the microphone does nothing."),
    ("#5a3fa0", "#fff", "Voice 146.520", "National simplex calling frequency."),
    ("#2a2d35", "#fff", "Read and write mail", "Winlink mail: inbox, new message, ICS forms."),
    ("#2a2d35", "#fff", "ICS-214 activity log", "Check-ins and notes for the net."),
    ("#2f63c9", "#fff", "Check the Pi clock", "Compare with your watch. Tap <b>The Pi clock is right</b>, or set it."),
    ("#8a1f2b", "#fff", "Shut down the Pi safely", "<b>Always</b> before unplugging the power."),
]

rows = "".join('<tr><td><div class="b" style="background:%s;color:%s">%s</div></td><td>%s</td></tr>' % r for r in ROWS)
HTML = """<!doctype html><html><head><meta charset="utf-8"><title>ELMHR Go-Kit Quick Card</title><style>
@page{size:letter;margin:0.45in}.page2{break-before:page}*{box-sizing:border-box}
body{font:14pt/1.3 "DejaVu Sans",Arial,sans-serif;color:#000;margin:0}
h1{font-size:26pt;margin:0}.sub{font-size:13pt;color:#333;margin:2px 0 10px}
.top{display:flex;gap:16px;align-items:flex-start}.steps{flex:1}
.box{border:3px solid #000;border-radius:12px;padding:8px 14px;margin-bottom:12px}
.box h2{font-size:18pt;margin:0 0 6px}ol{margin:0;padding-left:26px}li{margin:2px 0}
.qr{text-align:center;font-size:12pt}.url{font:bold 19pt "DejaVu Sans Mono",monospace;margin:4px 0}
.line{display:inline-block;border-bottom:2px solid #000;min-width:230px;height:1.1em}
table{width:100%;border-collapse:collapse}td{padding:6px 6px;vertical-align:middle;font-size:14pt}
td:first-child{width:43%}.b{border-radius:8px;padding:5px 10px;font-weight:bold;font-size:14pt;
-webkit-print-color-adjust:exact;print-color-adjust:exact}
.two{display:flex;gap:12px}.two .box{flex:1}.foot{font-size:10pt;color:#444;text-align:center;margin-top:4px}
</style></head><body>
<h1>ELMHR Go-Kit: Quick Card</h1><div class="sub">Winlink mail, APRS, nets and incident channels from one menu. No commands to remember.</div>
<div class="box" style="border-color:#2f63c9"><h2>0. Before you leave home</h2>With the Pi on a WiFi that has internet, tap <span class="b" style="background:#2f63c9;color:#fff">Stock up for the field</span> and wait for <b>Done</b> (1 to 10 minutes). The bar at the top must say <b>Last stocked up:</b> with today's date. Check the incident's channels and the team.</div>
<div class="top"><div class="steps">
<div class="box"><h2>1. Start up</h2><ol><li>Turn on the <b>radio</b>.</li>
<li>Plug in power to the <b>Pi</b>. Wait <b>2 minutes</b>.</li>
<li>Join WiFi: <span class="line"></span></li>
<li>Open the menu: scan the square, or type the address.</li></ol></div>
<div class="box"><h2>2. The menu</h2><div class="url">elmhr-pi.local:8090</div>
If that does not open, type:<br><span style="font:bold 17pt monospace">http://</span><span class="line" style="min-width:250px"></span><span style="font:bold 17pt monospace">:8090</span></div>
</div><div class="qr box">""" + QR + """<br>Scan with the phone camera</div></div>
<div class="two"><div class="box"><h2>If something is wrong</h2>
<b>"radio off?"</b>: turn the radio on, wait 30 seconds.<br>
<b>"Not running: ..."</b>: Advanced (PIN), then the matching Restart button.<br>
<b>Amber clock bar after a start:</b> tap it, then check the time.<br>
<b>Red power bar:</b> plug in or charge the battery.<br>
<b>Dark room:</b> tap <b>Night</b> (top right).</div>
<div class="box"><h2>Advanced PIN</h2><span class="line" style="min-width:150px"></span><br>
<span style="font-size:12pt">Ask the station lead. Keep this card with the go-kit.</span></div></div>
<div class="foot">Page 1 of 2 &middot; the buttons are on the back</div>
<div class="page2"><h1>ELMHR Go-Kit: The Buttons</h1><div class="sub">What each button on the menu does.</div>
<div class="box"><h2>3. The buttons</h2><table>""" + rows + """</table></div></div>
<div class="foot">ELMHR Go-Kit &middot; Copyright 2026 Don Chase, WQ6K &middot; Free for non-commercial use (PolyForm Noncommercial 1.0.0)</div>
</body></html>"""
open(sys.argv[1] if len(sys.argv) > 1 else "quick-card.html", "w").write(HTML)
