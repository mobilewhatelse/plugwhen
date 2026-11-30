"""Plugwhen and the quarter-hour peak guard in ONE fresh Home Assistant: they find each other by choosing the integration.

Run (from the repository root, the guard is expected next to it in ../viertelstunden-waechter):
  see tests/install/README.md, section "Both integrations". Takes a few minutes.
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import itest as it  # noqa: E402  (the helpers of the single test)

it.BASE = "http://localhost:18125"
it.CONTAINER = "both-test"


def log(ok, name, detail=""):
    it.log(ok, name, detail)


def option_suggestion(entry_id, field):
    """The value the options form suggests for a field (None if nothing)."""
    s, d = it.api("POST", "/api/config/config_entries/options/flow", {"handler": entry_id})
    suggested = None
    for f in d.get("data_schema", []):
        if f.get("name") == field:
            suggested = (f.get("description") or {}).get("suggested_value")
    it.api("DELETE", f"/api/config/config_entries/options/flow/{d.get('flow_id')}")
    return suggested


def guard_pause():
    """The guard's pause select with the attributes of the link, or None while the installed guard has no linked pause."""
    for e in it.states_like("_pause"):
        a = e.get("attributes") or {}
        if e["entity_id"].startswith("select.") and "plugwhen" not in e["entity_id"] and "pause_set_at" in a:
            return e["entity_id"]
    return None


def skip(name, why):
    """A prepared step that cannot run yet: printed, not counted as passed or failed."""
    print(f"SKIP  {name}  [{why}]", flush=True)


def pause_link(pw_id):
    """KONZEPT_PAUSE_KOPPLUNG case 9: the pause in both, the one set last wins, only read. Steps a-e need the guard with the link
    (attributes pause_until, pause_set_at, pause_source on its pause select); without it only f) runs: no error, no following."""
    mine = (it.find("select", "plugwhen_pause") or {}).get("entity_id")
    link = (it.find("switch", "plugwhen_link_pause") or {}).get("entity_id")
    log(bool(mine and link), "pause: Plugwhen's pause select and link switch are there", str((mine, link)))
    if not (mine and link):
        return
    theirs = guard_pause()
    attrs = lambda e: (it.state(e) or {}).get("attributes") or {}  # noqa: E731
    if theirs is None:   # f) the installed guard has no linked pause: Plugwhen pauses alone, without an error
        it.svc("select", "select_option", {"entity_id": mine, "option": "1h"})
        ok = it.wait_for(lambda: (it.state(mine) or {}).get("state") == "1h", 30)
        log(bool(ok) and attrs(mine).get("pause_partner") is False, "pause without a linked guard: Plugwhen pauses alone, no partner",
            json.dumps(attrs(mine)))
        it.svc("select", "select_option", {"entity_id": mine, "option": "off"})
        it.wait_for(lambda: (it.state(mine) or {}).get("state") == "off", 30)
        for step in ("a) guard 1 h -> Plugwhen follows", "b) Plugwhen -> guard follows", "c) ending follows",
                     "d) a new length follows", "e) link off: nothing follows; on again: the newer wins", "g) restart in the pause",
                     "h) both end at once, a message only where entered", "i) unloading one, the other runs on", "j) update of both"):
            skip(f"pause link {step}", "the installed guard has no linked pause yet (pause_set_at missing)")
        return
    # a) the guard is set, Plugwhen follows (same end, source partner)
    it.svc("select", "select_option", {"entity_id": theirs, "option": "1h"})
    ok = it.wait_for(lambda: attrs(mine).get("pause_until") and attrs(mine).get("pause_until") == attrs(theirs).get("pause_until"), 60)
    log(bool(ok) and attrs(mine).get("pause_source") == "partner" and attrs(mine).get("pause_partner") is True,
        "pause link a): set in the guard, Plugwhen shows the same pause (source partner)", json.dumps(attrs(mine)))
    # d) a new length in Plugwhen, the guard follows
    it.svc("select", "select_option", {"entity_id": mine, "option": "2h"})
    ok = it.wait_for(lambda: attrs(theirs).get("pause_until") == attrs(mine).get("pause_until") and attrs(theirs).get("pause_source") == "partner", 60)
    log(bool(ok), "pause link b) and d): set in Plugwhen with another length, the guard follows", json.dumps(attrs(theirs)))
    # c) ending in the guard ends Plugwhen's
    it.svc("select", "select_option", {"entity_id": theirs, "option": "off"})
    ok = it.wait_for(lambda: (it.state(mine) or {}).get("state") == "off", 60)
    log(bool(ok), "pause link c): ended in the guard, ended in Plugwhen", json.dumps(attrs(mine)))
    # e) link off: nothing follows; on again: the newer wins
    it.svc("switch", "turn_off", {"entity_id": link})
    it.svc("select", "select_option", {"entity_id": theirs, "option": "1h"})
    time.sleep(10)
    log((it.state(mine) or {}).get("state") == "off", "pause link e): link off in Plugwhen, the guard's pause is not followed")
    it.svc("switch", "turn_on", {"entity_id": link})
    ok = it.wait_for(lambda: (it.state(mine) or {}).get("state") != "off", 60)
    log(bool(ok), "pause link e): link on again, the newer pause wins", json.dumps(attrs(mine)))
    it.svc("select", "select_option", {"entity_id": theirs, "option": "off"})
    it.wait_for(lambda: (it.state(mine) or {}).get("state") == "off", 60)
    for step in ("g) restart in the pause", "h) both end at once, a message only where entered", "i) unloading one, the other runs on",
                 "j) update of both"):
        skip(f"pause link {step}", "needs a container restart or an hour of waiting: in the release chain of the guard")


def main():
    if not it.wait_ready():
        log(False, "Home Assistant starts")
        return
    ok, msg = it.onboard()
    log(ok, "Home Assistant starts and the test user exists", msg)
    if not ok:
        return
    it.wait_for(lambda: it.state("sensor.auto_ladestand") and it.state("sensor.auto_ladestand")["state"] not in ("unknown", "unavailable"), 120)

    # ---------- set up both ----------
    pw, err = it.flow_finish("/api/config/config_entries/flow", {"handler": "plugwhen", "show_advanced_options": False}, {})
    log(pw is not None, "Plugwhen is set up", err)
    wa, err = it.flow_finish("/api/config/config_entries/flow", {"handler": "viertelstunden_waechter", "show_advanced_options": False},
                             {"name": "Viertelstunden-Wächter", "grid_power": "sensor.netzbezug", "limit_kw": 10.0, "margin_kw": 0.5})
    log(wa is not None, "the quarter-hour peak guard is set up", err)
    if not (pw and wa):
        return
    pw_id = it.api("GET", "/api/config/config_entries/entry?domain=plugwhen")[1][0]["entry_id"]
    wa_id = it.api("GET", "/api/config/config_entries/entry?domain=viertelstunden_waechter")[1][0]["entry_id"]
    car = {"name": "Testauto", "odometer_entity": "sensor.auto_kilometerstand", "soc_entity": "sensor.auto_ladestand",
           "capacity_kwh": 60, "reserve_km": 100, "consumption_kwh_100": 20, "departure_entity": "input_datetime.abfahrt",
           "charge_kw_max": 11, "charge_kw_min": 1.4, "plugged_entity": "binary_sensor.auto_stecker"}
    res, err = it.flow_finish("/api/config/config_entries/subentries/flow", {"handler": [pw_id, "vehicle"]}, car)
    log(res is not None, "a vehicle is added to Plugwhen", err)
    it.svc("input_number", "set_value", {"entity_id": "input_number.auto_soc", "value": 10})

    plan = it.wait_for(lambda: it.find("sensor", "testauto_charge_plan"), 60)
    log(bool(plan), "Plugwhen has a charge plan sensor")
    if not plan:
        return
    pid = plan["entity_id"]
    ok = it.wait_for(lambda: it.state(pid)["state"] == "planned", 60)
    log(bool(ok), "the plan is made (battery low)", it.state(pid)["state"])

    # ---------- the options suggest each other ----------
    log(option_suggestion(pw_id, "waechter_entry") == wa_id, "Plugwhen suggests the installed quarter-hour peak guard", str(option_suggestion(pw_id, "waechter_entry")))
    log(option_suggestion(wa_id, "planner_entry") == pw_id, "the guard suggests the installed Plugwhen", str(option_suggestion(wa_id, "planner_entry")))

    # ---------- Plugwhen chooses the guard ----------
    s, d = it.api("POST", "/api/config/config_entries/options/flow", {"handler": pw_id})
    s2, d2 = it.api("POST", f"/api/config/config_entries/options/flow/{d['flow_id']}", {"waechter_entry": wa_id})
    log(s == 200 and d2.get("type") == "create_entry", "Plugwhen: the guard is chosen (no entities picked)", f"{d.get('type')} / {d2.get('type')}")

    forecast = None
    for e in it.states_like("viertelstunden_wachter"):
        if e["entity_id"].startswith("sensor.") and "hours" in e["attributes"] and "target_kw" in e["attributes"]:
            forecast = e["entity_id"]
    log(bool(forecast), "the guard has its forecast sensor", str(forecast))

    ok = it.wait_for(lambda: (it.state(pid) or {}).get("attributes", {}).get("load_entity") == forecast, 90)
    log(bool(ok), "Plugwhen found the forecast sensor of the guard by itself", str((it.state(pid) or {}).get("attributes", {}).get("load_entity")))

    # ---------- the guard chooses Plugwhen ----------
    s, d = it.api("POST", "/api/config/config_entries/options/flow", {"handler": wa_id})
    s2, d2 = it.api("POST", f"/api/config/config_entries/options/flow/{d['flow_id']}",
                    {"grid_power": "sensor.netzbezug", "mains_voltage": 230, "startup_mode": "restore", "planner_entry": pw_id})
    log(s == 200 and d2.get("type") == "create_entry", "the guard: Plugwhen is chosen (no entities picked)", f"{d.get('type')} / {d2.get('type')}")

    fc = "sensor.viertelstunden_wachter_typischer_bezug_jetzt_prognose"
    fc_entity = None
    for e in it.states_like("viertelstunden_wachter"):
        if e["entity_id"].startswith("sensor.") and "car_plan" in e["attributes"]:
            fc_entity = e["entity_id"]
    ok = it.wait_for(lambda: (it.state(fc_entity) or {}).get("attributes", {}).get("car_plan", {}).get("used") is True, 180) if fc_entity else None
    cp = (it.state(fc_entity) or {}).get("attributes", {}).get("car_plan", {}) if fc_entity else {}
    log(bool(ok) and cp.get("windows", 0) >= 1, "the guard reads the plan of Plugwhen (windows found by itself)", json.dumps(cp))

    # ---------- a second vehicle is found without any setting ----------
    car2 = dict(car, name="Zweitauto")
    res, err = it.flow_finish("/api/config/config_entries/subentries/flow", {"handler": [pw_id, "vehicle"]}, car2)
    log(res is not None, "a second vehicle is added to Plugwhen", err)
    time.sleep(20)
    ok = it.wait_for(lambda: (it.state(fc_entity) or {}).get("attributes", {}).get("car_plan", {}).get("configured") == 2, 420)  # the forecast is recomputed every 5 minutes
    log(bool(ok), "the guard counts both vehicles (found automatically, nothing set)",
        str((it.state(fc_entity) or {}).get("attributes", {}).get("car_plan", {})))

    # ---------- dashboards: the guard shows the planner's plans, Plugwhen delivers its own dashboard ----------
    s_w, d_w = it.api("POST", "/api/services/viertelstunden_waechter/create_dashboard?return_response", {})
    wresp = ((d_w or {}).get("service_response") or {}) if isinstance(d_w, dict) else {}
    wtext = json.dumps(wresp.get("config", wresp))  # the guard answers with the dashboard itself from 0.14.2 (before: under "config")
    ready = (it.find("sensor", "testauto_ready_for_departure") or {}).get("entity_id", "?")
    log(s_w == 200 and pid in wtext and f'"entity": "{ready}"' not in wtext and "ladeplan_berechnen" not in wtext and "charge_plan_enabled" not in wtext,
        "the guard's dashboard shows only the charge plan of Plugwhen (no own plan, readiness stays on Plugwhen's dashboard)",
        f"{s_w} {len(wtext)} chars")
    s_p, d_p = it.api("POST", "/api/services/plugwhen/create_dashboard?return_response", {})
    ptext = json.dumps((d_p or {}).get("service_response") or {}) if isinstance(d_p, dict) else ""
    log(s_p == 200 and pid in ptext and "zweitauto" in ptext.lower(), "Plugwhen's dashboard has both vehicles", f"{s_p} {len(ptext)} chars")
    log(s_p == 200 and "repository=viertelstunden-waechter" not in ptext,
        "with the guard installed Plugwhen's dashboard has no card 'Goes well with: Viertelstunden-Waechter'")

    # ---------- taking over from the guard: a car the guard knows is filled in when it is added to Plugwhen ----------
    gcar = {"name": "Gastauto", "soc_entity": "sensor.test_last", "target_soc": 80, "capacity_kwh": 77, "departure_entity": "input_datetime.abfahrt",
            "charge_kw_max": 7.4, "charge_kw_min": 1.4, "house_base_kw": 0.5, "charge_efficiency": 90}
    res, err = it.flow_finish("/api/config/config_entries/subentries/flow", {"handler": [wa_id, "vehicle"]}, gcar)
    log(res is not None, "the guard gets a car that Plugwhen does not have yet", err)
    s, d = it.api("POST", "/api/config/config_entries/subentries/flow", {"handler": [pw_id, "vehicle"]})
    sugg = {}
    for f in (d or {}).get("data_schema", []) if isinstance(d, dict) else []:
        v = f.get("default", (f.get("description") or {}).get("suggested_value"))
        if v is not None:
            sugg[f["name"]] = v
    note = ((d or {}).get("description_placeholders") or {}).get("taken_over", "") if isinstance(d, dict) else ""
    log(s == 200 and sugg.get("name") == "Gastauto" and sugg.get("soc_entity") == "sensor.test_last" and sugg.get("capacity_kwh") == 77
        and sugg.get("charge_kw_max") == 7.4 and "departure_entity" not in sugg and "Gastauto" in note,
        "adding a vehicle to Plugwhen is filled in from the guard (name, state of charge, capacity, power; not the departure)",
        json.dumps({k: sugg.get(k) for k in ("name", "soc_entity", "capacity_kwh", "charge_kw_max", "departure_entity")}) + " | " + note)
    if isinstance(d, dict) and d.get("flow_id"):
        it.api("DELETE", f"/api/config/config_entries/subentries/flow/{d['flow_id']}")

    pause_link(pw_id)

    logs = subprocess.run(["docker", "logs", it.CONTAINER], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace").stdout
    errs = [ln for ln in logs.splitlines() if ("plugwhen" in ln.lower() or "viertelstunden" in ln.lower()) and (" ERROR " in ln or "Traceback" in ln)]
    log(not errs, "no errors of either integration in the log", "; ".join(errs[:3]))


if __name__ == "__main__":
    try:
        main()
    finally:
        fails = [ln for ok, ln in it.REPORT if not ok]
        print(f"\n{len(it.REPORT) - len(fails)} of {len(it.REPORT)} checks passed")
        with open("tests/install/report_both.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(ln for _, ln in it.REPORT) + "\n")
        sys.exit(1 if fails else 0)
