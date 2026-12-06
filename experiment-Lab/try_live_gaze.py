"""Try the live gaze view on its own, without running the experiment.

Usage (from experiment-Lab):  .venv/bin/python try_live_gaze.py   (or: uv run try_live_gaze.py)

- Shows the task layout (empty boxes) full screen, exactly as `show_live_gaze` does in
  the experiment.
- With the eye tracker dummied (devices.py, `disabled_funcs`), the MOUSE stands in for
  gaze: move it over the boxes. Press Escape to quit.
- The lab layout (2560 x 1440 screen, 256 px images) is scaled down proportionally if
  this screen is smaller, so it also fits on a laptop.
"""

import json
from pathlib import Path

import pandas as pd
from psychopy import core, visual

from devices import EyeTracker
from experiment import show_live_gaze
from utils import get_stim_layout, prepare_sess

LAB_SCREEN = (2560, 1440)
LAB_IMG_SIZE = 256
ALLOWED_KEYS = ["a", "x", "m", "l"]  # * only needed to build a trial


def lab_layout():
    """Layout of the lab screen, computed from a real trial (all trials share it)."""
    exp_dir = Path(__file__).parent
    images = {p.stem: p for p in (exp_dir / "images").iterdir() if p.suffix == ".png"}
    seq_file = sorted((exp_dir / "sequences").glob("session_*.csv"))[0]
    sequences = pd.read_csv(seq_file, dtype=str).head(1)
    trial = prepare_sess(
        images, list(images), sequences, ALLOWED_KEYS, list(LAB_SCREEN), 1
    )[0][0]
    return get_stim_layout(
        trial["x_pos"], LAB_IMG_SIZE, -LAB_IMG_SIZE, (LAB_IMG_SIZE, LAB_IMG_SIZE)
    )


def scale_layout(layout, factor):
    return [
        {
            "name": s["name"],
            "pos": (s["pos"][0] * factor, s["pos"][1] * factor),
            "size": (s["size"][0] * factor, s["size"][1] * factor),
        }
        for s in layout
    ]


def main():
    win = visual.Window(fullscr=True, units="pix", color=[0, 0, 0])

    # * Window size in PsychoPy "pix" units (on a Mac retina screen `win.size` counts
    # * physical pixels, twice as many)
    scale = 2 if win.useRetina else 1
    width, height = win.size[0] / scale, win.size[1] / scale

    factor = min(1.0, width / LAB_SCREEN[0], height / LAB_SCREEN[1])
    layout = scale_layout(lab_layout(), factor)
    print(f"Screen {width:.0f} x {height:.0f} pix, layout scaled by {factor:.2f}")
    print(json.dumps([s["name"] for s in layout]))

    eye_tracker = EyeTracker("100.1.1.1")
    if not eye_tracker.is_dummy:
        print("WARNING: real eye tracker connected; this script does not calibrate it.")

    show_live_gaze(win, eye_tracker, layout)

    win.close()
    core.quit()


if __name__ == "__main__":
    main()
