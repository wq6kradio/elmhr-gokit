#!/usr/bin/env python3
# ELMHR go-kit dashboard builder  --  Copyright 2026 Don Chase, WQ6K
"""Builds gokit-dash.json (Grafana, uid elmhr-gokit) for the Pi: Winlink sessions, packet/APRS activity, power.
Data source: the ICS-214 kit's InfluxDB (uid elmhr-influx, bucket cwlp).   Usage: build-gokit-dash.py OUT.json"""
import json, sys

DS = {"type": "influxdb", "uid": "elmhr-influx"}
B = 'from(bucket: "cwlp") |> range(start: v.timeRangeStart, stop: v.timeRangeStop)'
panels, pid = [], [0]


def add(typ, title, x, y, w, h, query, **extra):
    pid[0] += 1
    p = {"id": pid[0], "type": typ, "title": title, "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": h},
         "targets": [{"refId": "A", "datasource": DS, "query": query}]}
    p.update(extra)
    panels.append(p)


def row(title, y):
    pid[0] += 1
    panels.append({"id": pid[0], "type": "row", "title": title, "collapsed": False, "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []})


def stat(title, x, y, query, unit="none", color="blue", decimals=0, thresholds=None, noval="0"):
    add("stat", title, x, y, 4, 4, query, options={"colorMode": "background", "graphMode": "none", "textMode": "value",
        "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}},
        fieldConfig={"defaults": {"unit": unit, "decimals": decimals, "noValue": noval, "color": {"mode": "thresholds"},
                     "thresholds": {"mode": "absolute", "steps": thresholds or [{"color": color, "value": None}]}}, "overrides": []})


WL = B + ' |> filter(fn: (r) => r._measurement == "winlink")'
PK = B + ' |> filter(fn: (r) => r._measurement == "packet" and r._field == "n")'
PW = B + ' |> filter(fn: (r) => r._measurement == "power")'
GREEN_RED = [{"color": "green", "value": None}, {"color": "red", "value": 1}]

row("Winlink mail", 0)
stat("Sessions", 0, 1, WL + ' |> filter(fn: (r) => r._field == "sent") |> group() |> count()')
stat("Messages sent", 4, 1, WL + ' |> filter(fn: (r) => r._field == "sent") |> group() |> sum()', color="green")
stat("Messages received", 8, 1, WL + ' |> filter(fn: (r) => r._field == "received") |> group() |> sum()', color="green")
stat("Failed tries", 12, 1, WL + ' |> filter(fn: (r) => r._field == "sent" and r.result != "ok") |> group() |> count()',
     thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 1}])
add("table", "Winlink sessions (newest first)", 0, 5, 24, 8,
    WL + ' |> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value") |> group()'
    ' |> keep(columns: ["_time", "gateway", "result", "sent", "received", "dur_s", "freq_khz", "subjects", "error"])'
    ' |> sort(columns: ["_time"], desc: true)',
    options={"showHeader": True, "cellHeight": "sm"},
    fieldConfig={"defaults": {}, "overrides": [
        {"matcher": {"id": "byName", "options": "_time"}, "properties": [{"id": "displayName", "value": "Time"}, {"id": "custom.width", "value": 170}]},
        {"matcher": {"id": "byName", "options": "result"}, "properties": [{"id": "custom.cellOptions", "value": {"type": "color-text"}},
         {"id": "mappings", "value": [{"type": "value", "options": {"ok": {"color": "green", "index": 0}, "fail": {"color": "red", "index": 1}, "error": {"color": "orange", "index": 2}}}]}]},
        {"matcher": {"id": "byName", "options": "dur_s"}, "properties": [{"id": "unit", "value": "s"}, {"id": "displayName", "value": "Time on air"}]},
        {"matcher": {"id": "byName", "options": "freq_khz"}, "properties": [{"id": "displayName", "value": "kHz"}]}]})

row("Packet and APRS", 13)
stat("Packets heard", 0, 14, PK + ' |> filter(fn: (r) => r.dir == "rx") |> group() |> count()')
stat("Packets sent", 4, 14, PK + ' |> filter(fn: (r) => r.dir == "tx") |> group() |> count()', color="purple")
stat("Stations heard", 8, 14, PK + ' |> filter(fn: (r) => r.dir == "rx") |> group(columns: ["call"]) |> count()'
     ' |> group() |> count()', color="green")
stat("Last audio level", 12, 14, B + ' |> filter(fn: (r) => r._measurement == "packet" and r._field == "level") |> group() |> last()',
     thresholds=[{"color": "orange", "value": None}, {"color": "green", "value": 25}, {"color": "orange", "value": 71}], noval="-")
add("timeseries", "Packets per 10 minutes", 0, 18, 12, 8,
    PK + ' |> group(columns: ["dir"]) |> aggregateWindow(every: 10m, fn: count, createEmpty: true)'
    ' |> map(fn: (r) => ({_time: r._time, _value: r._value, _field: if r.dir == "rx" then "heard" else "sent"}))',
    fieldConfig={"defaults": {"custom": {"drawStyle": "bars", "fillOpacity": 70, "lineWidth": 1}, "decimals": 0}, "overrides": []})
add("timeseries", "Receive audio level (aim 30-50)", 12, 18, 12, 8,
    B + ' |> filter(fn: (r) => r._measurement == "packet" and r._field == "level") |> group()'
    ' |> aggregateWindow(every: 5m, fn: mean, createEmpty: false) |> map(fn: (r) => ({_time: r._time, _value: r._value, _field: "level"}))',
    fieldConfig={"defaults": {"min": 0, "max": 100, "custom": {"thresholdsStyle": {"mode": "area"}},
                 "thresholds": {"mode": "absolute", "steps": [{"color": "transparent", "value": None},
                                {"color": "green", "value": 30}, {"color": "transparent", "value": 50}]}}, "overrides": []})
add("table", "Stations heard (most first)", 0, 26, 24, 8,
    PK + ' |> filter(fn: (r) => r.dir == "rx") |> group(columns: ["call"])'
    ' |> reduce(identity: {heard: 0, last: time(v: 0)}, fn: (r, accumulator) => ({heard: accumulator.heard + 1,'
    ' last: if r._time > accumulator.last then r._time else accumulator.last}))'
    ' |> group() |> keep(columns: ["call", "heard", "last"]) |> sort(columns: ["heard"], desc: true) |> limit(n: 30)',
    options={"showHeader": True, "cellHeight": "sm"},
    fieldConfig={"defaults": {}, "overrides": [{"matcher": {"id": "byName", "options": "last"},
                 "properties": [{"id": "displayName", "value": "Last heard"}, {"id": "unit", "value": "dateTimeAsLocal"}]}]})

row("Power", 34)
stat("Battery", 0, 35, PW + ' |> filter(fn: (r) => r._field == "batt_pct") |> last()', unit="percent", noval="no battery hat",
     thresholds=[{"color": "red", "value": None}, {"color": "orange", "value": 20}, {"color": "green", "value": 40}])
stat("Battery volts", 4, 35, PW + ' |> filter(fn: (r) => r._field == "batt_v") |> last()', unit="volt", decimals=2, noval="-")
stat("Low power now", 8, 35, PW + ' |> filter(fn: (r) => r._field == "undervolt") |> last()', thresholds=GREEN_RED,
     noval="-")
stat("Pi temperature", 12, 35, PW + ' |> filter(fn: (r) => r._field == "temp_c") |> last()', unit="celsius",
     thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 70}, {"color": "red", "value": 80}], noval="-")
stat("12 V supply", 16, 35, PW + ' |> filter(fn: (r) => r._field == "supply_v") |> last()', unit="volt", decimals=1, noval="no sensor",
     thresholds=[{"color": "red", "value": None}, {"color": "orange", "value": 11.5}, {"color": "green", "value": 12.0}])
add("timeseries", "Battery, 12 V supply and temperature", 0, 39, 24, 8,
    PW + ' |> filter(fn: (r) => r._field == "batt_pct" or r._field == "temp_c" or r._field == "undervolt" or r._field == "supply_v")'
    ' |> aggregateWindow(every: 5m, fn: mean, createEmpty: false)',
    fieldConfig={"defaults": {}, "overrides": [{"matcher": {"id": "byName", "options": "undervolt"},
                 "properties": [{"id": "custom.drawStyle", "value": "bars"}, {"id": "color", "value": {"mode": "fixed", "fixedColor": "red"}}]}]})
WX = B + ' |> filter(fn: (r) => r._measurement == "weather")'
F = ' |> map(fn: (r) => ({r with _value: r._value * 9.0 / 5.0 + 32.0}))'
INHG = ' |> map(fn: (r) => ({r with _value: r._value * 0.02953}))'
row("Weather (BME280 sensor, weather-setup.sh)", 47)
stat("Temperature", 0, 48, WX + ' |> filter(fn: (r) => r._field == "temp_c") |> last()' + F, unit="fahrenheit", noval="no sensor")
stat("Humidity", 4, 48, WX + ' |> filter(fn: (r) => r._field == "hum") |> last()', unit="humidity", noval="-")
stat("Pressure at the kit", 8, 48, WX + ' |> filter(fn: (r) => r._field == "hpa") |> last()' + INHG, unit="pressurehg", decimals=2, noval="-")
add("timeseries", "Temperature (\u00b0F)", 0, 52, 12, 8,
    WX + ' |> filter(fn: (r) => r._field == "temp_c") |> aggregateWindow(every: 10m, fn: mean, createEmpty: false)' + F +
    ' |> map(fn: (r) => ({_time: r._time, _value: r._value, _field: "temperature"}))',
    fieldConfig={"defaults": {"unit": "fahrenheit", "decimals": 0, "color": {"mode": "fixed", "fixedColor": "orange"}}, "overrides": []})
add("timeseries", "Pressure at the kit (inHg): falling = weather getting worse", 12, 52, 12, 8,
    WX + ' |> filter(fn: (r) => r._field == "hpa") |> aggregateWindow(every: 10m, fn: mean, createEmpty: false)' + INHG +
    ' |> map(fn: (r) => ({_time: r._time, _value: r._value, _field: "pressure"}))',
    fieldConfig={"defaults": {"unit": "pressurehg", "decimals": 2, "color": {"mode": "fixed", "fixedColor": "blue"}}, "overrides": []})
pid[0] += 1
panels.append({"id": pid[0], "type": "text", "title": "", "gridPos": {"x": 16, "y": 1, "w": 8, "h": 4},
               "options": {"mode": "markdown", "content": "**ELMHR Go-Kit**  \nWinlink, packet, power and weather for this Pi.  \n"
                           "Copyright 2026 Don Chase, WQ6K"}})

dash = {"uid": "elmhr-gokit", "title": "ELMHR Go-Kit", "tags": ["elmhr"], "timezone": "browser", "schemaVersion": 39,
        "refresh": "1m", "time": {"from": "now-24h", "to": "now"}, "editable": False, "panels": panels,
        "description": "ELMHR Go-Kit -- Copyright 2026 Don Chase, WQ6K (PolyForm Noncommercial 1.0.0)"}
json.dump(dash, open(sys.argv[1] if len(sys.argv) > 1 else "gokit-dash.json", "w"), indent=1)
