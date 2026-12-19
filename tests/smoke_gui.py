"""Headless smoke test of the real PKStudio GUI object (needs torch/cv2/ultralytics).

Run from the Run folder:   python tests/smoke_gui.py
Builds the Tk window without showing it, round-trips the settings, runs the
Run 3 validation / snapshot / warning code and (optionally) the Movement
resolver on a Detection_Records.csv.  It does NOT run YOLO or need a video.

   python tests/smoke_gui.py "<path to ..._Detection_Records.csv>"
"""
import csv
import importlib.util
import json
import os
import tempfile
import sys
import tkinter as tk

os.environ["PK_STUDIO_CUDA_RELAUNCHED"] = "1"   # skip the CUDA relaunch bootstrap
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("pkstudio_main", os.path.join(HERE, "..", "PKStudio.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

root = tk.Tk()
root.withdraw()
app = m.Run1App(root)
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not cond:
        failures.append(name)


# --- road geometry ---
g = app.run3_geometry_vars
for key, val in (("lane_entry_motorcycle_m", "1.5"), ("lane_entry_car_m", "3.25"),
                 ("lane_opp_motorcycle_m", "1.2"), ("lane_opp_car_m", "3.0"), ("median_m", "0")):
    g[key].set(val)
check("W_entry total", app.run3_w_entry_text.get() == "W_entry = 4.750 m", app.run3_w_entry_text.get())
check("W_opp total", app.run3_w_opp_text.get() == "W_opp = 4.200 m", app.run3_w_opp_text.get())

# --- Gap Acceptance conflict table given by the user ---
check("Gap conflict table (the 3-leg junction is what it always was)", m.site_gap_conflicts("t_full") == {
    "1-3-4": ["2-3-4"],
    "1-3-6-7": ["2-3-4", "5-6-7", "5-6-3-1"],
    "5-6-3-1": ["2-3-4", "1-3-6-7"],
}, str(m.site_gap_conflicts("t_full")))

check("Gap paths and conflict table cover the same subject movements", set(m.GAP_PATHS) == set(m.RUN3_GAP_CONFLICT_MAP))

# 1.71.0: a zone with its own width (motorcycle lane + car lane) overrides the side
g["zone3_moto_m"].set("1.5")
g["zone3_car_m"].set("3.0")
check("zone width = both lanes", app._run3_snapshot_config()["zone_width_m"] == {3: 4.5}, str(app._run3_snapshot_config().get("zone_width_m")))
g["zone3_moto_m"].set("")
g["zone3_car_m"].set("")

# --- settings round trip ---
st = app.get_settings()
for key in m.RUN3_GEOMETRY_KEYS:
    g[key].set("")
app.set_settings(st)
check("settings round-trip", [g[k].get() for k in m.RUN3_GEOMETRY_KEYS] == ["0", "0", "1.5", "3.25", "1.2", "3.0", "0"] + [""] * len(m.ZONE_WIDTH_KEYS))

# --- the width of a side is one number (1.59.2); the four lanes are only for older projects ---
check("without a width the side is its two lanes (older projects)", app.run3_widths() == (4.75, 4.2), str(app.run3_widths()))
old = json.loads(json.dumps(st))
for k in ("width_entry_m", "width_opp_m"):
    old["run3"].pop(k, None)
for k in m.RUN3_GEOMETRY_KEYS:
    g[k].set("")
app.set_settings(old)
check("a project from before: the width of each side = its two lanes together", (g["width_entry_m"].get(), g["width_opp_m"].get()) == ("4.75", "4.2"), str((g["width_entry_m"].get(), g["width_opp_m"].get())))
for k in m.RUN3_LEGACY_LANE_KEYS:
    g[k].set("")
g["width_entry_m"].set("4"); g["width_opp_m"].set("3.9")
check("the width of the whole side alone is enough (no motorcycle lane)", app.run3_widths() == (4.0, 3.9) and app.run3_w_entry_text.get() == "W_entry = 4.000 m", app.run3_w_entry_text.get())
check("the validation accepts it (LDP needs only the two widths)", app.validate_run3_settings() is True)
cfg_w = app._run3_snapshot_config()
check("the run gets W_entry and W_opp from them", (cfg_w["w_entry_m"], cfg_w["w_opp_m"]) == (4.0, 3.9), str((cfg_w["w_entry_m"], cfg_w["w_opp_m"])))
g["width_opp_m"].set("")
try:
    app.validate_run3_settings()
    check("a side without a width is refused (LDP needs it)", False)
except ValueError as exc:
    check("a side without a width is refused (LDP needs it)", "opposite" in str(exc), str(exc))
g["lane_entry_motorcycle_m"].set("0"); g["lane_entry_car_m"].set("4"); g["width_entry_m"].set("")
check("a motorcycle lane of 0 is allowed (the other lane is the whole side)", app.run3_widths()[0] == 4.0)
for k, v in (("width_entry_m", ""), ("width_opp_m", ""), ("lane_entry_motorcycle_m", "1.5"), ("lane_entry_car_m", "3.25"), ("lane_opp_motorcycle_m", "1.2"), ("lane_opp_car_m", "3.0"), ("median_m", "0")):
    g[k].set(v)

# --- validation / snapshot ---
check("validate_run3_settings", app.validate_run3_settings() is True)
cfg = app._run3_snapshot_config()
check("snapshot geometry", cfg["geometry"]["lane_entry_car_m"] == 3.25)
g["lane_entry_car_m"].set("abc")
try:
    app.validate_run3_settings()
    check("non-numeric width rejected", False)
except ValueError:
    check("non-numeric width rejected", True)
g["lane_entry_car_m"].set("3.25")
check("warnings is a list", isinstance(app.collect_run3_warnings(), list))
# --- 'use the Align instead of PPM / Perspective' is ticked from the start (1.59.6): with no Align yet nothing is refused and PPM / Perspective is used ---
check("the Align is ticked from the start", m.RUN3_DEFAULTS["align_enabled"] is True and app.run3_align_enabled_var.get() is True)
app.run3_align_var.set("")
check("ticked and no Align yet: the validation does not refuse (nothing to refuse)", app.validate_run3_settings() is True)
check("... the run uses no Align (PPM / Perspective instead)", app._run3_snapshot_config()["align"] is None)
check("... and the user is told so (a warning, not an error)", any("ยังไม่ได้จัดแนว" in w for w in app.collect_run3_warnings()), str(app.collect_run3_warnings())[:200])
app.run3_align_var.set(json.dumps({"pairs": [{"s": [0, 0], "d": [0, 0]}], "kind": "helmert", "scale": 0.05, "video_size": [1280, 720]}))
try:
    app.validate_run3_settings()
    check("an Align that exists but cannot be built is still refused with its reason", False)
except ValueError as exc:
    check("an Align that exists but cannot be built is still refused with its reason", "Align" in str(exc), str(exc)[:100])
app.run3_align_var.set("")

# --- optional: Movement resolver on a real Detection_Records.csv ---
if len(sys.argv) > 1:
    with open(sys.argv[1], encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    tracks, summaries = app._run3_build_tracks(rows, [])
    mv, status, seqs = app._run3_build_movement_index(tracks, summaries)
    from collections import Counter
    print("movement counts:", Counter(mv.values()))
    print("status counts  :", Counter(status.values()))
    check("every track classified", set(mv) == {str(t) for t in tracks})

# --- worker threads reach the UI only through the queue (no Tk call from the thread) ---
import threading
import time
seen = []
th = threading.Thread(target=lambda: (app.update_ui(status="from worker"),
                                      app.post_ui(lambda: seen.append(threading.current_thread() is threading.main_thread()))))
th.start()
th.join()
end = time.time() + 1.0
while time.time() < end and not seen:
    root.update()
    time.sleep(0.01)
check("UI queue: callback posted by a worker thread runs on the main thread", seen == [True] and app.status_var.get() == "from worker", str(seen))
check("default paths are relative to the program folder", m.DEFAULT_MODEL.endswith(os.path.join("Input", "Model", "best.pt")), m.DEFAULT_MODEL)

# --- window layout: five steps + a run bar with the ready-to-run list ---
check("five steps in order", [app.notebook.tab(i, "text") for i in range(5)] == ["① คลิปวิดีโอ", "② ทางแยก", "③ ตัวชี้วัด", "④ การแสดงผลและไฟล์", "⑤ ตรวจจับและติดตาม"])
_ind = app._indicator_nb
check("the indicators have a page each, with ● / ○ for on / off", [_ind.tab(i, "text").lstrip("●○ ") for i in range(len(_ind.tabs()))] == ["LDP", "Lateral Clearance", "Gap + Headway", "TTC", "PET", "Speed", "เกณฑ์ความเสี่ยง"]
      and _ind.tab(0, "text").startswith("● ") and len(_ind.tabs()) == 7, str([_ind.tab(i, "text") for i in range(len(_ind.tabs()))]))
app.run3_pet_enabled_var.set(False)
check("an indicator that is switched off shows ○ on its page", _ind.tab(4, "text").startswith("○ "))
app.run3_pet_enabled_var.set(True)
# the device choices: Auto / CPU / GPU 0 / GPU DirectML (any maker); DirectML is the Windows backend for AMD / Intel
app.device_var.set("GPU DirectML")
check("device 'GPU DirectML' resolves to the directml backend", app.resolve_device() == "directml")
app.device_var.set("CPU")
check("device CPU resolves to cpu", app.resolve_device() == "cpu")
app.device_var.set("Auto")
# the groups fold: the title stays, the contents go; the tracker group starts folded; "ย่อทั้งหมด / ขยายทั้งหมด" act on a whole page
_site = [v for k, v in app._sections.items()][1]                      # the groups of tab 2
app.root.update()
_f, _set_open, _c = _site[0]
_h_open = _f.winfo_height()
_set_open(False)
app.root.update()
check("a folded group is shorter and still shows its title", 1 < _f.winfo_height() < _h_open, f"{_h_open} -> {_f.winfo_height()}")
_set_open(True)
app.root.update()
check("... and unfolds again", _f.winfo_height() == _h_open, f"{_f.winfo_height()}")
_tracker = [v for k, v in app._sections.items()][-1][-1]
check("the tracker group starts folded", _tracker[2] is True and _tracker[0].winfo_height() < 80, str(_tracker[0].winfo_height()))
app.refresh_checklist()
check("run bar lists model / clips / zones / lines / widths / output", set(app.check_labels) == {"model", "clips", "zones", "lines", "widths", "output"})
check("no clips yet: the START text has no count", app.start_button.cget("text") == "▶ เริ่มวิเคราะห์", app.start_button.cget("text"))
app.clips_panel.add_videos([("C:/x/a.mp4", "S/d")])
app.refresh_checklist()
check("a newly added clip starts with no result video", app.clips_panel.clips[0]["save_video"] is False)
app.trajectory_position_var.set("Top")
app.run3_perspective_enabled_var.set(True)
check("warning: road-plane calibration with Trajectory Position = Top", any("Trajectory Position" in w for w in app.collect_run3_warnings()))
app.trajectory_position_var.set("Bottom")
check("no such warning with Bottom", not any("Trajectory Position" in w for w in app.collect_run3_warnings()))
app.run3_perspective_enabled_var.set(False)
app.draw_center_var.set(True)
check("runtime snapshot knows about the decision-point option", app._runtime_snapshot().get("show_decision_point") is True)
app.draw_center_var.set(False)
check("one clip is a list of one", "1 คลิป" in app.start_button.cget("text"), app.start_button.cget("text"))
# "continues the previous clip" only marks the tracking / IDs: each clip keeps its own time range and recording
app.clips_panel.clear()
app.clips_panel.add_videos([("C:/x/a.mp4", "S"), ("C:/x/b.mp4", "S")])
app.clips_panel.clips[0].update({"analysis_start_s": "0:00", "analysis_end_s": "0:30", "save_video": True})
app.clips_panel.clips[1].update({"analysis_start_s": "0:30.01", "analysis_end_s": "0:59.99", "save_video": True, "continues_previous": True})
app.clips_panel.refresh()
_v = [tuple(app.clips_panel.tree.item(i, "values"))[1:] for i in app.clips_panel.tree.get_children()]          # (without the number of the clip)
check("list: a continued clip still shows its own time range and recording, plus the continue mark",
      _v[0][1] == "0:00 – 0:30" and _v[1][1] == "0:30.01 – 0:59.99" and _v[1][2] == "ตลอดช่วงวิเคราะห์" and _v[1][5].startswith("↳") and _v[0][5] == "" and _v[0][3] == "ไม่บันทึก" and _v[0][4] == "ไม่บันทึก", str(_v))
_nc = app.clips_panel._new_clip("C:/x/n.mp4", "S")
check("a new clip: no recording of any kind (normal, X-Y, X-Y on the drone) and it continues the clip before",
      not _nc["save_video"] and not _nc["xy_video"] and not _nc["drone_video"] and _nc["continues_previous"] is True, str(_nc))
# the indicator pages offer only the zones of the site type
app.run3_site_type_var.set("x_open")
app.root.update()
app.run3_speed_zone_vars[8].set(True)
app.run3_site_type_var.set("t_small")
app.root.update()
_shown_z = sorted({z for b, z, v, _lk in app._zone_btns if b.grid_info()})
check("site type 3-leg small: only Zone 1-4 are offered in the indicator pages", _shown_z == [1, 2, 3, 4], str(_shown_z))
check("a zone that the site type has not got is off and cannot be ticked", not app.run3_speed_zone_vars[8].get())
app.run3_site_type_var.set("x_open")
app.root.update()
check("another site type with the zone again: every zone that may be ticked is ticked", app.run3_speed_zone_vars[8].get() and all(app.run3_ttc_zone_vars[z].get() and app.run3_pet_zone_vars[z].get() for z in range(1, 9)) and all(app.run3_lc_zone_vars[z].get() for z in range(2, 8)) and not app.run3_lc_zone_vars[1].get() and not app.run3_lc_zone_vars[8].get() and sorted({z for b, z, v, _lk in app._zone_btns if b.grid_info()}) == list(range(1, 9)))
app.run3_site_type_var.set("t_full")
# the settings the program starts with (default_settings.json)
import re as _re
_raw = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "default_settings.json"), encoding="utf-8").read()
check("default_settings.json points at no other place (no drive path, video, model or drone picture)", not _re.search(r'[A-Za-z]:[\\/]|\.mp4|\.pt"|/Users/', _raw), "")
for _v in (app.video_var, app.model_var, app.output_var, app.zone_line_config_var):
    _v.set("")                                              # (a fresh program has none of them: the defaults do not bring any)
check("the defaults are applied", app.load_default_settings() is True)
check("default settings: no video, model, output or zone file", not app.video_var.get() and not app.model_var.get() and not app.output_var.get() and not app.zone_line_config_var.get())
check("default settings: the road width is 0 (the lane widths are used until it is filled in)", app.run3_geometry_vars["width_entry_m"].get() == "0" and app.run3_geometry_vars["width_opp_m"].get() == "0")
check("default settings: Lateral Clearance does not start with Zone 1 and 8", not app.run3_lc_zone_vars[1].get() and not app.run3_lc_zone_vars[8].get() and not m.RUN3_DEFAULTS["lc_zones"].count(1) and not m.RUN3_DEFAULTS["lc_zones"].count(8))
check("default settings: the indicators start with every zone of the site type ticked (as in the user's project)", all(sorted(z for z, v in vm.items() if v.get()) == [1, 2, 3, 4, 5, 6, 7] for vm in (app.run3_speed_zone_vars, app.run3_pet_zone_vars, app.run3_ttc_zone_vars)) and sorted(z for z, v in app.run3_lc_zone_vars.items() if v.get()) == [2, 3, 4, 5, 6, 7], "")
check("default settings: the indicator settings of the user are there", app.run3_headway_enabled_var.get() is True and app.run3_ttc_decision_var.get() == "by_type", "")
# the names offered when saving: Run_<code>_<day> / Zone_<code>_<day>, from the paths already chosen
_site = os.path.join(tempfile.mkdtemp(prefix="pk_names_"), "Sites", "HIS_case_test")
os.makedirs(os.path.join(_site, "Runs"))
app.output_var.set(os.path.join(_site, "Runs"))
app.clips_panel.clear()
app.clips_panel.add_videos([("F:/x/Video/his/2026_09_03/20260903_074029A.mp4", "2026_09_03")])
_pn, _zn, _fd = app.suggest_file_names()
check("saving offers Run_<code>_<day>.json, Zone_<code>_<day>.json and the Config_Save folder of the day", (_pn, _zn) == ("Run_HIS_2026_09_03.json", "Zone_HIS_2026_09_03.json")
      and _fd == os.path.join(_site, "Config_Save", "2026_09_03"), str((_pn, _zn, _fd)))
app.clips_panel.clear()
app.clips_panel.add_videos([("F:/x/20260907_073251A.mp4", "")])
check("the day is read from the file name when the clip has no day folder", app.suggest_file_names()[0] == "Run_HIS_2026_09_07.json", app.suggest_file_names()[0])
app.output_var.set("")
app.zone_line_config_var.set("")
app.video_var.set("")
app.clips_panel.clear()
check("nothing to go on: the old name", app.suggest_file_names()[0].endswith("_project.json") and app.suggest_file_names()[1] == "")
app.clips_panel.clear()
from tkinter import messagebox as _mb
_shown = []
_mb.showinfo = lambda *a, **k: _shown.append(a)
app.notebook.select(2)
app.start_analysis()
check("START with an empty list explains what to do and goes to step 1", len(_shown) == 1 and app.notebook.index(app.notebook.select()) == 0 and not app.running, str(_shown))
check("every indicator has its own switch in its group", all(hasattr(app, n) for n in ("run3_ldp_enabled_var", "run3_lc_enabled_var", "run3_gap_enabled_var", "run3_ttc_enabled_var", "run3_pet_enabled_var", "run3_speed_enabled_var")))
check("reference mapping text widget exists (Gap Acceptance group)", hasattr(app, "run3_reference_text"))

# --- background reading / writing gives exactly the same frames, in order ---
import tempfile as _tf
import numpy as _np
_cv2 = m.cv2
_d = _tf.mkdtemp(prefix="pk_bg_")
_src = os.path.join(_d, "src.avi")
_w = _cv2.VideoWriter(_src, _cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (64, 48))
for _i in range(20):
    _w.write(_np.full((48, 64, 3), 10 * _i + 5, dtype=_np.uint8))
_w.release()
_direct = []
_c = _cv2.VideoCapture(_src)
while True:
    _ok, _f = _c.read()
    if not _ok:
        break
    _direct.append(int(_f.mean()))
_c.release()
_c = _cv2.VideoCapture(_src)
_r = m.BackgroundFrameReader(_c, lambda n: True, 0, None)
_bg = []
while True:
    _ok, _f = _r.next()
    if not _ok:
        break
    _bg.append(int(_f.mean()))
_r.close()
_c.release()
check("background reader: same frames in the same order as reading directly", _bg == _direct and len(_bg) == 20, str(_bg[:5]))
_c = _cv2.VideoCapture(_src)
_r = m.BackgroundFrameReader(_c, lambda n: n % 2 == 0, 0, 10)       # decode every 2nd frame, stop after frame 10
_got = []
while True:
    _ok, _f = _r.next()
    if not _ok:
        break
    _got.append(None if _f is None else int(_f.mean()))
_r.close()
_c.release()
_c = _cv2.VideoCapture(_src)
_r = m.BackgroundFrameReader(_c, lambda n: True, 0, 6)
_r.prepare = lambda fr: int(fr.mean()) + 1000                        # (the main loop puts the YOLO letterbox here)
_prep = []
while True:
    _ok, _f = _r.next()
    if not _ok:
        break
    _prep.append((int(_f.mean()), _r.prepared))
_r.close()
_c.release()
check("background reader: what prepare() made belongs to the frame next() returned", all(p == f + 1000 for f, p in _prep[1:]) and len(_prep) == 6, str(_prep))
check("background reader: skipped frames come as None, stops at the last frame of the window", len(_got) == 10 and _got[1] is None and _got[0] == _direct[0] and _got[2] == _direct[2], str(_got))

class _StuckCap:
    def read(self):
        time.sleep(1.5)                       # a disk that was disconnected: the reading does not come back (for a while)
        return False, None
    def grab(self):
        return False
    def release(self):
        pass
_stuck = m.BackgroundFrameReader(_StuckCap(), lambda n: True, 0, None)
_t0 = time.time()
_r = _stuck.next(timeout=0.3)
check("background reader: with a time limit it answers None when no frame comes (the main loop can look at the disk)", _r is None and time.time() - _t0 < 1.2, f"{_r} {time.time() - _t0:.2f}s")
_stuck.close()
_out = os.path.join(_d, "out.avi")
_bw = m.BackgroundVideoWriter(_cv2.VideoWriter(_out, _cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (64, 48)))
for _i in range(15):
    _bw.write(_np.full((48, 64, 3), 15 * _i + 5, dtype=_np.uint8))
_bw.release()
_bw.release()                                                    # a second release is harmless
_c = _cv2.VideoCapture(_out)
_vals = []
while True:
    _ok, _f = _c.read()
    if not _ok:
        break
    _vals.append(int(_f.mean()))
_c.release()
check("background writer: every frame written, in order", len(_vals) == 15 and all(b2 > a2 for a2, b2 in zip(_vals, _vals[1:])), str(_vals[:5]))
check("Auto precision: FP16 is not used on the GTX 16 series", (not m.torch.cuda.is_available()) or ("GTX 16" not in m.torch.cuda.get_device_name(0)) or m.fp16_is_faster(0) is False)

root.destroy()
print("FAILED: " + ", ".join(failures) if failures else "ALL OK")
sys.exit(1 if failures else 0)
